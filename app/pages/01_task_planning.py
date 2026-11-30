import streamlit as st

from app.common import (
    calculate_routes,
    available_hours,
    context,
    current_data_mode,
    plot_grid,
    presentation_mode,
    recommended_route_key,
    routes_diverge,
    title,
)
from app.ui.components import (
    empty_state,
    info_banner,
    metric_card,
    mission_status_bar,
    risk_card,
    route_card,
    section_header,
)
from src.risk.explainability import explain_route
from src.risk.decision import assess_route_decision
from src.utils.config import load_config


title("任务规划", "配置低空任务，比较气象风险并核查机型阈值")
config, task, profile, grid = context()
routes, errors = calculate_routes(task, st.session_state.get("storm", False))
recommended_key = recommended_route_key(routes)
recommended = routes.get(recommended_key) if recommended_key else None
risk_value = recommended.expected_risk if recommended else None
uncertainty = recommended.risk_std if recommended else 0.0
route_status = ("候选路径重合" if recommended and current_data_mode() == "REAL_HISTORICAL" and not routes_diverge(routes)
                else "推荐路线" if recommended else "无可用结果")
mission_status_bar(task, risk_value, uncertainty, route_status, getattr(grid,'valid_time',None))
decision = assess_route_decision(grid, recommended, profile, current_data_mode())
if decision["status"] == "REJECT":
    info_banner("机型阈值检查", " 超限因素："+"、".join(decision['violations']) if decision['violations'] else " 当前条件下无可行航线。", "warning")
else:
    info_banner("预测气象阈值检查通过", " 已检查风速、侧风、阵风、降水与能见度输入。", "success")
with st.expander("数据与机型说明", expanded=False):
    st.write(f"{profile['name']}：风速上限 {profile['wind_safe_mps']} m/s，侧风上限 {profile['crosswind_safe_mps']} m/s，阵风上限 {profile['gust_safe_mps']} m/s，降水上限 {profile['rain_safe_mm_h']} mm/h，能见度下限 {profile['visibility_safe_m']} m。")

map_column, control_column = st.columns([7, 3], gap="large")
with map_column:
    section_header("航线与气象分布", "空间分布",
                   f"{grid.shape[0]}×{grid.shape[1]} 网格 · {grid.cell_size_m:.0f} 米网格间距")
    highlights = []
    if recommended:
        explanation = explain_route(grid, recommended, profile, config["risk"]["weights"])
        if explanation["highest_risk_segment"]:
            highlights = [explanation["highest_risk_segment"]]
        plot_grid(grid, profile, config["risk"]["weights"], routes, variable="expected", highlights=highlights)
    else:
        empty_state("暂无任务航线", "设置起飞时间、高度和端点，然后点击“生成候选航线”。")

with control_column:
    section_header("任务参数", "规划设置")
    control_container = st.expander("任务设置", expanded=not presentation_mode())
    with control_container:
        with st.form("task_form"):
            profiles = load_config("uav_profiles.yaml")
            selected = st.selectbox(
                "无人机参数",
                list(profiles),
                index=list(profiles).index(task["profile"]),
                format_func=lambda key: profiles[key]["name"],
            )
            height = st.selectbox("飞行高度 (m)", [60, 80, 100, 120],
                                  index=[60, 80, 100, 120].index(task["height"]))
            start_cols = st.columns(2)
            sr = start_cols[0].number_input("起点行", 0, grid.shape[0] - 1, int(task["start"][0]))
            sc = start_cols[1].number_input("起点列", 0, grid.shape[1] - 1, int(task["start"][1]))
            end_cols = st.columns(2)
            er = end_cols[0].number_input("终点行", 0, grid.shape[0] - 1, int(task["goal"][0]))
            ec = end_cols[1].number_input("终点列", 0, grid.shape[1] - 1, int(task["goal"][1]))
            hours = available_hours()
            hour = st.slider("相对起始时间 (h)", hours[0], hours[-1], task["hour"])
            risk_weight = st.slider("风险规避权重", 0.0, 15.0, float(task["risk_weight"]), 0.5)
            uncertainty_weight = st.slider("不确定性规避权重", 0.0, 20.0,
                                           float(task.get("uncertainty_weight", 4.0)), 0.5)
            if st.form_submit_button("生成候选航线", type="primary", width="stretch"):
                if hour not in hours:
                    st.error("该时刻处于资料空档，请选择其他时间；当前任务任务设定值。")
                    st.stop()
                st.session_state.task = dict(
                    height=height, hour=hour, start=(sr, sc), goal=(er, ec), profile=selected,
                    risk_weight=risk_weight, uncertainty_weight=uncertainty_weight,
                )
                st.session_state.storm = False
                st.session_state.pop("dynamic_result", None)
                st.rerun()

    section_header("起点气象", "当前任务时刻")
    weather = grid.weather(task["start"])
    weather_cols = st.columns(2)
    with weather_cols[0]:
        metric_card("风速", f"{weather['wind_speed']:.1f}", "m/s", "任务起点")
    with weather_cols[1]:
        metric_card("阵风", f"{weather['gust']:.1f}", "m/s", "源数据高度：10 米")
    metric_card("能见度", f"{weather['visibility']/1000:.1f}", "km",
                f"降水 {weather['rain']:.2f} mm/h", "success")

    section_header("风险评分", "航线评价")
    if recommended:
        risk_card(recommended.expected_risk, recommended.risk_interval[0], recommended.risk_interval[1],
                  recommended.high_risk_probability)
        st.caption("任务平均评分超阈比例：采样中整条航线平均风险评分超过设定阈值的占比。")
    else:
        empty_state("无可行航线", "请调整端点、时间或机型参数后重新生成。")

for error in errors.values():
    st.error(f"无可行航线 · {error}")

section_header("候选航线", "四种规划方法",
               "各方案使用相同气象输入、机型约束和任务端点")
route_columns = st.columns(4)
unsafe_threshold = config["risk"].get("threshold", config["risk"]["critical"])
for column, key in zip(route_columns, ["direct", "shortest", "weather", "robust"]):
    with column:
        current = routes.get(key)
        unsafe = None
        if current:
            segments = explain_route(grid, current, profile, config["risk"]["weights"])["segments"]
            unsafe = sum(segment["expected_risk"] > unsafe_threshold for segment in segments) / len(segments) if segments else 0.0
        route_card(key, current, recommended=key == recommended_key and routes_diverge(routes), unsafe_ratio=unsafe)

if current_data_mode() == "REAL_HISTORICAL" and all(k in routes for k in ("shortest", "weather", "robust")) and not routes_diverge(routes):
    info_banner(
        "候选路径重合",
        " 当前任务的最短路径、气象优化与稳健规划经过相同网格。",
        "warning",
    )

with st.expander("端点坐标与航线指标", expanded=False):
    st.caption(
        f"起点 {grid.latlon(task['start'])} · 终点 {grid.latlon(task['goal'])} · "
        f"数据来源 {grid.source}"
    )
    from app.common import route_table
    st.dataframe(route_table(routes), hide_index=True, width="stretch")
