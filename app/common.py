import folium
import json
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
import requests

from src.data.demo import demo_grid
from src.data.weather_client import OpenMeteoClient
from src.data.real_dataset import load_validation_config
from src.data.replay import replay_time
from src.data.local_field import PhysicsInspiredLocalizer
from src.evaluation.real_backtest import snapshot_to_grid
from src.models.hybrid_corrector import ValidationGatedHybridCorrector
from src.models.uncertainty import ResidualDistribution
from src.models.weather_corrector import WeatherCorrector
from src.models.replay_service import hybrid_replay_artifacts, hybrid_replay_forecast
from src.planner.grid import WeatherGrid
from src.planner.baselines import compare_routes
from src.risk.probabilistic import RiskEvaluator
from src.utils.config import load_config
from app.ui.components import inject_styles, info_banner, render_header, render_sidebar
from app.ui.theme import COLORS as THEME_COLORS, MODE_STYLE, ROUTE_COLORS, plotly_layout

COLORS = ROUTE_COLORS
NAMES = {"direct": "直飞对照", "shortest": "最短路径", "weather": "气象优化", "robust": "稳健规划", "budget": "风险预算路线"}
ROOT = Path(__file__).resolve().parents[1]


def current_data_mode():
    selected = st.session_state.get("data_mode")
    if selected in {"DEMO_SYNTHETIC", "REAL_HISTORICAL", "LOCALIZED_EXPERIMENTAL", "LIVE_FORECAST"}:
        return selected
    mode = st.query_params.get("mode")
    if mode in {"DEMO_SYNTHETIC", "REAL_HISTORICAL", "LOCALIZED_EXPERIMENTAL", "LIVE_FORECAST"}:
        return mode
    return "DEMO_SYNTHETIC"


@st.cache_data(show_spinner=False)
def real_mode_metadata():
    model_manifest = json.loads((ROOT / "outputs/real/models/manifest.json").read_text(encoding="utf-8"))
    dataset_manifest = json.loads((ROOT / "data/processed/paired/dataset_manifest.json").read_text(encoding="utf-8"))
    return {
        "data_mode": "REAL_HISTORICAL",
        "forecast_source": "Open-Meteo Previous Runs best_match",
        "reference_source": "ERA5-Seamless + ZSHC METAR visibility",
        "forecast_issue_init_time": "unavailable_by_provider",
        "lead_time": "+24 h fixed offset",
        "model_version": f"real_models_v1 / {model_manifest['selected_model']}",
        "dataset_version": dataset_manifest["dataset_version"],
        "risk_model_version": "continuous_risk_v0.2",
        "residual_calibration_version": model_manifest["uncertainty"]["version"],
    }


@st.cache_data(show_spinner=False)
def localized_mode_metadata():
    model = json.loads((ROOT / "outputs/spatial/models/manifest.json").read_text(encoding="utf-8"))
    spatial = json.loads((ROOT / "data/processed/spatial/local_static_features_manifest.json").read_text(encoding="utf-8"))
    return {
        "data_mode": "LOCALIZED_EXPERIMENTAL",
        "background_forecast": "Open-Meteo Previous Runs best_match / +24 h fixed offset",
        "static_spatial_sources": "AWS Terrain Tiles DEM + OpenStreetMap",
        "models_by_variable": model["models_by_target"],
        "local_field_version": "local_field_v04_physics_inspired",
        "static_feature_hash": spatial["feature_sha256"],
        "parameter_status": "assumed physics-inspired parameters; not fitted on Test",
        "independent_high_resolution_local_truth": False,
    }


@st.cache_data(show_spinner=False)
def _real_test_data():
    columns = ["time", "information_time", "point_id", "latitude", "longitude", "height_m", "source",
               "source_reference", "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature",
               "humidity", "wind_speed_reference", "wind_direction_reference", "gust_reference", "rain_reference",
               "visibility_reference", "temperature_reference", "humidity_reference", "pair_usable_full_risk", "split"]
    frame = pd.read_parquet(ROOT / "data/processed/paired/real_weather_pairs.parquet", columns=columns,
                            filters=[("split", "=", "test")])
    frame.time = pd.to_datetime(frame.time, utc=True)
    frame.information_time = pd.to_datetime(frame.information_time, utc=True)
    return frame


@st.cache_resource(show_spinner=False)
def _real_artifacts():
    model = WeatherCorrector.load(ROOT / "outputs/real/models/models/weather_corrector_selected.joblib")
    manifest = json.loads((ROOT / "outputs/real/models/manifest.json").read_text(encoding="utf-8"))
    residuals = {int(height): ResidualDistribution.load(ROOT / "outputs/real/models" / path)
                 for height, path in manifest["uncertainty"]["altitude_banks"].items()}
    return model, residuals


@st.cache_data(show_spinner=False)
def _localized_corrected_test():
    model = ValidationGatedHybridCorrector.load(ROOT / "outputs/spatial/models/validation_gated_hybrid.joblib")
    return model.predict(_real_test_data())


@st.cache_resource(show_spinner=False)
def _localized_artifacts():
    manifest = json.loads((ROOT / "outputs/spatial/models/manifest.json").read_text(encoding="utf-8"))
    residuals = {int(height): ResidualDistribution.load(ROOT / "outputs/spatial/models" / name)
                 for height, name in manifest["residual_banks"].items()}
    localizer = PhysicsInspiredLocalizer.from_files(
        ROOT / "data/processed/spatial/local_static_features.parquet", ROOT / "config/local_field_v04.yaml")
    return residuals, localizer


def _real_grid(task):
    config = load_validation_config(ROOT / "config/validation_mvp.yaml")
    optimized = task.get("optimized", False)
    from api.adapters.core_adapter import real_test_data
    data = hybrid_replay_forecast() if optimized else real_test_data()
    hour = int(task.get("hour", 0))
    valid_time = replay_time(data, hour)
    snapshot = data[(data.time == valid_time) & (data.height_m == task["height"])]
    model, residuals = hybrid_replay_artifacts()[:2] if optimized else _real_artifacts()
    corrected = snapshot if optimized else model.predict(snapshot)
    residuals[int(task["height"])].assert_available(corrected.information_time.iloc[0], model.kind)
    grid = snapshot_to_grid(corrected, config, reference=False, residual=residuals[int(task["height"])])
    grid.valid_time = pd.Timestamp(valid_time)
    grid.information_time = corrected.information_time.iloc[0]
    if task.get("decision_time"):
        cutoff = pd.Timestamp(task["decision_time"])
        if not grid.information_time <= cutoff <= grid.valid_time:
            raise ValueError("候选预报须在决策时刻可用，且决策时刻不得晚于起飞时刻。")
    return grid


def _localized_grid(task):
    config = load_validation_config(ROOT / "config/validation_mvp.yaml")
    data = _localized_corrected_test()
    hour = int(task.get("hour", 0))
    valid_time = replay_time(data, hour)
    snapshot = data[(data.time == valid_time) & (data.height_m == task["height"])]
    residuals, localizer = _localized_artifacts()
    residuals[int(task["height"])].assert_available(snapshot.information_time.iloc[0], "validation_gated_hybrid")
    background = snapshot_to_grid(snapshot, config, reference=False, residual=residuals[int(task["height"])])
    grid = localizer.apply(background, int(task["height"]), role="forecast")
    grid.valid_time = pd.Timestamp(valid_time)
    grid.information_time = snapshot.information_time.iloc[0]
    return grid


@st.cache_data(ttl=900, show_spinner=False)
def _live_weather(height, hour):
    return OpenMeteoClient().fetch(30.25, 120.15, height_m=height, days=2).iloc[hour]


def _live_grid(task):
    from api.adapters.core_adapter import build_grid
    try:
        return build_grid("LIVE_FORECAST",task["height"],int(task.get("hour",0)),optimized=True,
                          spatial_weather=task.get("spatial_weather",False))
    except (requests.RequestException,ValueError) as exc:
        weather_connection_error(exc)
        st.stop()


def weather_connection_error(exc):
    from src.data.forecast_store import service_message
    st.error(service_message(exc)+'。' if isinstance(exc,requests.RequestException) else str(exc))
    st.caption('重新连接后继续生成任务；左侧可切换历史回放。')
    if st.button('重新连接气象服务',key='weather_retry'):st.rerun()


def context():
    mode = current_data_mode()
    config = load_config()
    task = st.session_state.get("task", dict(height=80, hour=0, start=(2, 2), goal=(22, 22),
                                             profile="demo_quad", risk_weight=6., uncertainty_weight=4.))
    task = dict(task, optimized=mode == "REAL_HISTORICAL" and st.session_state.get("optimized_planning", True))
    if int(task["hour"]) not in available_hours(mode):
        task = dict(task, hour=available_hours(mode)[0])
        st.session_state.task = task
        st.info("原任务时刻不在当前数据模式的资料范围内，已切换到首个可用时刻。")
    if mode != "DEMO_SYNTHETIC" and (max(*task["start"], *task["goal"]) >= 21):
        task = dict(task, start=(2, 2), goal=(18, 18), hour=0)
        st.session_state.task = task
    profile = load_config("uav_profiles.yaml")[task["profile"]]
    storm = st.session_state.get("storm", False)
    if mode == "REAL_HISTORICAL":
        grid = _real_grid(task)
    elif mode == "LOCALIZED_EXPERIMENTAL":
        grid = _localized_grid(task)
    elif mode == "LIVE_FORECAST":
        grid = _live_grid(task)
        if getattr(grid,'forecast_status','')=='cached_after_error':
            st.caption(f'使用最近一次预报 · 获取于 {grid.information_time.tz_convert("Asia/Shanghai"):%m/%d %H:%M}（北京时间）')
    else:
        grid = demo_grid(config["demo"], task["height"], task["hour"], storm)
    st.session_state.task = task
    return config, task, profile, grid


def available_hours(mode=None):
    """Valid elapsed-hour offsets, including gaps between frozen experiment periods."""
    mode = mode or current_data_mode()
    if mode == "REAL_HISTORICAL":
        from api.adapters.core_adapter import weather_timeline
        return [frame["hour"] for frame in weather_timeline(mode)["frames"]]
    if mode == "LOCALIZED_EXPERIMENTAL":
        times = _real_test_data().time.drop_duplicates().sort_values()
        return [int((time - times.iloc[0]).total_seconds() / 3600) for time in times]
    return list(range(48))


def grid_for_task(task, storm=False, data_mode=None):
    mode = data_mode or current_data_mode()
    config = load_config()
    return (_real_grid(task) if mode == "REAL_HISTORICAL" else _localized_grid(task)
            if mode == "LOCALIZED_EXPERIMENTAL" else _live_grid(task) if mode == "LIVE_FORECAST"
            else demo_grid(config["demo"], task["height"], task["hour"], storm))


def calculate_routes(task, storm=False, data_mode=None):
    config = load_config()
    profile = load_config("uav_profiles.yaml")[task["profile"]]
    mode = data_mode or current_data_mode()
    grid = grid_for_task(task, storm, mode)
    return compare_routes(grid, task["start"], task["goal"], profile, config["risk"]["weights"],
                          critical=config["risk"]["critical"], risk_weight=task["risk_weight"],
                          uncertainty_weight=task.get("uncertainty_weight", 4.),
                          energy_weight=config["planner"]["energy_weight"],
                          enforce_physical_limits=task.get("optimized", False))


def title(name, description, compact=False):
    inject_styles()
    options = ["DEMO_SYNTHETIC", "REAL_HISTORICAL", "LOCALIZED_EXPERIMENTAL", "LIVE_FORECAST"]
    requested = st.query_params.get("mode", "REAL_HISTORICAL")
    if requested not in options:
        requested = "REAL_HISTORICAL"
    # Reattach shared widget values before registration on each page. Otherwise
    # Streamlit's page-scoped widget cleanup restores the first mode on navigation.
    st.session_state["page_data_mode"] = st.session_state.get(
        "page_data_mode", st.session_state.get("data_mode", requested))
    initialized = bool(st.session_state.get("data_mode_initialized", False))
    mode_names = {"DEMO_SYNTHETIC": "模拟演示", "REAL_HISTORICAL": "历史回放",
                  "LOCALIZED_EXPERIMENTAL": "局地气象实验", "LIVE_FORECAST": "实时预报"}
    selected = st.sidebar.selectbox("数据模式", options, key="page_data_mode", format_func=mode_names.get,
                                    help="选择历史预报、实时预报、地形修正场或模拟天气。")
    st.session_state["presentation_mode"] = st.session_state.get(
        "presentation_mode", str(st.query_params.get("presentation", "0")).lower() in {"1", "true", "yes"})
    presentation = st.sidebar.toggle("演示视图", key="presentation_mode",
                                     help="放大地图和关键指标。")
    effective = selected if initialized else requested
    if st.session_state.get("data_mode") != effective:
        st.session_state.storm = False
        st.session_state.pop("dynamic_result", None)
        if "task" in st.session_state:
            st.session_state.task = {k: v for k, v in st.session_state.task.items() if k != "decision_time"}
    st.session_state["data_mode"] = effective
    st.session_state["data_mode_initialized"] = True
    if st.query_params.get("mode") != effective:
        st.query_params["mode"] = effective
    mode = current_data_mode()
    if mode == "REAL_HISTORICAL" and not compact:
        st.session_state["optimized_planning"] = st.session_state.get("optimized_planning", True)
        def clear_decision_cutoff():
            if "task" in st.session_state:
                st.session_state.task = {k: v for k, v in st.session_state.task.items() if k != "decision_time"}
        st.sidebar.checkbox("气象校正与机型限制", key="optimized_planning", on_change=clear_decision_cutoff,
                            help="使用按气象变量校正的预报与机型限制。关闭后回放原始预报基线。")
    model, dataset = "Raw", "DEMO-v0.2"
    if mode == "REAL_HISTORICAL":
        metadata = real_mode_metadata()
        model, dataset = "Raw / Validation Selected", "2025-v1"
        if st.session_state.get("optimized_planning", True):
            model = "Variable-gated Hybrid / Physical Constraints"
            metadata = dict(metadata, model_version="validation_gated_hybrid_v1",
                            residual_calibration_version="hybrid_empirical_bootstrap_by_altitude_v1",
                            models_by_target=hybrid_replay_artifacts()[2]["models_by_target"],
                            planning_policy="optimized; original benchmark remains raw")
    elif mode == "LOCALIZED_EXPERIMENTAL":
        metadata = localized_mode_metadata()
        model, dataset = "Variable-gated Hybrid", "2025-v1 + spatial-v0.4"
    elif mode == "LIVE_FORECAST":
        model, dataset = "Raw + Validation Residual", "LIVE"
    render_sidebar(mode, presentation)
    render_header(mode, model, dataset, name, description)
    if compact:
        return
    if mode == "REAL_HISTORICAL":
        info_banner("历史回放", " 使用提前 24 小时的预报规划航线，按 ERA5 气象资料与站点观测评价结果。", "success")
        with st.expander("预报来源与版本", expanded=False):
            st.write('预报：Open-Meteo 历史预报；参考风雨：ERA5；参考能见度：ZSHC 站点观测。')
            st.write('气象校正：'+('分变量校正' if st.session_state.get('optimized_planning',True) else '验证集选定方案'))
            st.caption("端点由任务设置指定；评分超阈比例为采样中风险评分超过设定阈值的次数占比。")
    elif mode == "LOCALIZED_EXPERIMENTAL":
        info_banner("地形修正场", " 在历史预报上，按 DEM 地形与 OSM 地表、建筑特征估计局地气象。", "info")
        with st.expander("地形修正参数与来源", expanded=False):
            st.caption("修正方法：参数化地形风场估计。输入：区域预报、地形高程和地表特征。")
    elif mode == "LIVE_FORECAST":
        info_banner("实时预报", " Open-Meteo 区域 9 点预报，覆盖未来 48 个整点。", "info")
        st.caption("预报误差采样采用历史验证集残差；资料获取时间随任务结果显示。")
    else:
        info_banner("模拟天气", " 使用预设风雨场和模拟误差，支持阵风事件与路线调整。", "info")


def presentation_mode():
    return bool(st.session_state.get("presentation_mode", False))


def routes_diverge(routes):
    paths = [tuple(route.nodes) for key, route in routes.items() if key in {"shortest", "weather", "robust"}]
    return len(set(paths)) > 1 if paths else False


def recommended_route_key(routes):
    feasible = {key: route for key, route in routes.items() if route.feasible}
    if not feasible:
        return None
    if not routes_diverge(routes) and "shortest" in feasible:
        return "shortest"
    candidates = {key: route for key, route in feasible.items() if key in {"weather", "robust"}}
    return min(candidates or feasible, key=lambda key: (feasible[key].expected_risk, feasible[key].distance_m))


def route_table(routes):
    return pd.DataFrame([{"方案": NAMES[key], "可行": r.feasible, "原因": r.reason,
                          "距离 (m)": round(r.distance_m), "点估计风险": round(r.risk, 3),
                          "预计风险 E[R]": round(r.expected_risk, 3), "风险标准差": round(r.risk_std, 3),
                          "90%采样区间": f"{r.risk_interval[0]:.3f}–{r.risk_interval[1]:.3f}",
                          "任务均值超阈概率": round(r.high_risk_probability, 3),
                          "局部概率暴露": round(r.probability_exposure, 3),
                          "最大点风险": round(r.max_risk, 3), "用时 (min)": round(r.duration_s / 60, 1),
                          "估计能耗 (Wh)": round(r.energy_wh, 1)} for key, r in routes.items()])


def plot_grid(grid, profile, weights, routes=None, variable="risk", heading=45, highlights=None):
    aliases = {"risk": "point", "expected": "mean", "uncertainty": "std", "probability": "probability"}
    if variable in aliases:
        values = RiskEvaluator(grid, profile, weights).surface(heading)[aliases[variable]]
    elif variable == "crosswind":
        values = np.abs(grid.fields["wind_speed"] * np.sin(np.deg2rad(grid.fields["wind_direction"] - heading)))
    else:
        values = grid.fields[variable]
    risk_like = variable in aliases
    label={'risk':'风险评分','expected':'平均风险评分','uncertainty':'风险评分标准差','probability':'评分超阈比例','crosswind':'侧风（m/s）','wind_speed':'风速（m/s）','gust':'阵风（m/s）','rain':'降水（mm/h）','visibility':'能见度（m）'}.get(variable,variable)
    colorscale = [[0, "#0f766e"], [.35, "#2dd4bf"], [.58, "#fbbf24"], [.78, "#fb923c"], [1, "#f43f5e"]]
    fig = go.Figure(go.Heatmap(z=values, colorscale=colorscale if risk_like else "Turbo",
                             colorbar=dict(title=label, thickness=12, len=.72, x=1.02),
                             hovertemplate="网格行 %{y} · 列 %{x}<br>"+label+" %{z:.3f}<extra></extra>",
                             **(dict(zmin=0, zmax=1) if risk_like else {})))
    diverged = routes_diverge(routes or {})
    for key, route in (routes or {}).items():
        width = 5 if key == "robust" and diverged else 3 if key in {"weather", "robust"} else 2
        fig.add_trace(go.Scatter(x=[p[1] for p in route.nodes], y=[p[0] for p in route.nodes],
                                name=NAMES.get(key, key), mode="lines",
                                opacity=.52 if key == "direct" else .92,
                                line=dict(color=COLORS.get(key, THEME_COLORS["primary"]), width=width,
                                          dash="dot" if key == "shortest" else "dash" if not route.feasible or key == "direct" else "solid"),
                                hovertemplate=f"{NAMES.get(key, key)}<br>航程 {route.distance_m/1000:.2f} km<br>平均风险评分 {route.expected_risk:.3f}<extra></extra>"))
    if grid.blocked:
        fig.add_trace(go.Scatter(x=[p[1] for p in grid.blocked], y=[p[0] for p in grid.blocked],
                                mode="markers", name="模拟禁飞区", marker=dict(symbol="square", color="#0f172a", size=14)))
    for segment in highlights or []:
        a, b = segment["start"], segment["end"]
        fig.add_trace(go.Scatter(x=[a[1], b[1]], y=[a[0], b[0]], mode="lines+markers",
                                name=f"高风险段 {segment['index']}", line=dict(color="#dc2626", width=8),
                                text=[f"预计风险 {segment['expected_risk']:.3f} / 侧风 {segment['crosswind_mps']:.1f} m/s / 阵风 {segment['gust_mps']:.1f} m/s"] * 2,
                                hovertemplate="%{text}<extra></extra>"))
    if routes:
        anchor = routes.get("robust") or next(iter(routes.values()))
        if anchor.nodes:
            start, goal = anchor.nodes[0], anchor.nodes[-1]
            fig.add_trace(go.Scatter(x=[start[1]], y=[start[0]], name="起点", mode="markers",
                                     marker=dict(size=14, color=THEME_COLORS["success"], symbol="circle", line=dict(color="white", width=2))))
            fig.add_trace(go.Scatter(x=[goal[1]], y=[goal[0]], name="终点", mode="markers",
                                     marker=dict(size=15, color=THEME_COLORS["critical"], symbol="diamond", line=dict(color="white", width=2))))
    fig.update_layout(**plotly_layout(None, 690 if presentation_mode() else 590,
                      margin=dict(l=26, r=42, t=24, b=34), xaxis_title="东向网格列",
                      yaxis_title="北向网格行", yaxis=dict(scaleanchor="x", gridcolor=THEME_COLORS["grid"]),
                      xaxis=dict(gridcolor=THEME_COLORS["grid"]),
                      legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0,
                                  bgcolor="rgba(6,16,29,.72)", font=dict(color=THEME_COLORS["muted"])), dragmode="pan"))
    st.plotly_chart(fig, width="stretch")


def probability_geojson(grid, heading, profile, weights):
    output = grid.geojson(heading, profile, weights)
    surface = RiskEvaluator(grid, profile, weights).surface(heading)
    for feature in output["features"]:
        p = feature["properties"]
        node = (p["row"], p["col"])
        p.update({key: float(surface[key][node]) for key in ["mean", "std", "probability", "low", "high"]})
        p["uncertainty_source"] = grid.residual_model.metadata.get("source") if grid.residual_model else "none"
    return output


def folium_map(grid, routes, profile, weights):
    center = grid.latlon((grid.shape[0] // 2, grid.shape[1] // 2))
    view = folium.Map(location=center, zoom_start=13, tiles="OpenStreetMap")
    def style(feature):
        props = feature["properties"]
        risk = props["mean"]
        color = "#0f172a" if props["blocked"] else ("#22c55e" if risk < .25 else "#facc15" if risk < .5 else "#fb923c" if risk < .75 else "#dc2626")
        return dict(fillColor=color, fillOpacity=.45, weight=.3, color=color)
    risk_layer = folium.FeatureGroup(name="Expected risk field", show=True)
    folium.GeoJson(probability_geojson(grid, 45, profile, weights), style_function=style,
                   tooltip=folium.GeoJsonTooltip(fields=["mean", "std", "probability"])).add_to(risk_layer)
    risk_layer.add_to(view)
    for key, route in routes.items():
        layer = folium.FeatureGroup(name=NAMES[key], show=True)
        folium.PolyLine([grid.latlon(p) for p in route.nodes], color=COLORS[key],
                        weight=6 if key == "robust" and routes_diverge(routes) else 3,
                        opacity=.55 if key == "direct" else .95,
                        dash_array="8 7" if key in {"direct", "shortest"} else None,
                        tooltip=f"{NAMES[key]} · {route.distance_m/1000:.2f} km · risk {route.expected_risk:.3f}").add_to(layer)
        layer.add_to(view)
    anchor = routes.get("robust") or next(iter(routes.values()), None)
    if anchor and anchor.nodes:
        folium.Marker(grid.latlon(anchor.nodes[0]), tooltip="START", icon=folium.Icon(color="green", icon="play")).add_to(view)
        folium.Marker(grid.latlon(anchor.nodes[-1]), tooltip="GOAL", icon=folium.Icon(color="red", icon="flag")).add_to(view)
        view.fit_bounds([grid.latlon(anchor.nodes[0]), grid.latlon(anchor.nodes[-1])], padding=(28, 28))
    folium.LayerControl(collapsed=False, position="topright").add_to(view)
    components.html(view.get_root().render(), height=560)
    st.caption("底图 © OpenStreetMap contributors；地图脚本及瓦片需要网络。风险层按 45° 航向展示，路线按各段实际航向计算。")
