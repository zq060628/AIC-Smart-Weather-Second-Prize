import numpy as np
import pandas as pd
import streamlit as st

from app.common import calculate_routes, context, current_data_mode, grid_for_task, available_hours, title
from app.ui.charts import flight_window_chart
from app.ui.components import empty_state, info_banner, metric_card, risk_level, section_header, window_card
from src.risk.crosswind import wind_components
from src.utils.geo import bearing
from src.data.replay import window_semantics


title("飞行窗口", "比较连续候选起飞时刻的风险、不确定性、阵风与侧风负荷")
config, task, profile, initial_grid = context()
semantics = window_semantics(current_data_mode())
info_banner("时间口径", " 历史模式按提前 24 小时的预报逐时回放；实时模式按同一批预报比较未来时刻；模拟模式采用预设天气。", "info")
rows = []
hours = set(available_hours())
base_time = (getattr(initial_grid, "valid_time", None)
             if current_data_mode() != "DEMO_SYNTHETIC"
             else pd.Timestamp(config["demo"]["start_time"]) + pd.Timedelta(hours=task["hour"]))
with st.spinner("计算候选起飞时刻…"):
    for offset in range(6):
        candidate = dict(task, hour=task["hour"] + offset)
        candidate_time = pd.Timestamp(base_time) + pd.Timedelta(hours=offset)
        route = None
        if candidate["hour"] in hours:
            candidate_grid = grid_for_task(candidate, st.session_state.get("storm", False), current_data_mode())
            routes, _ = calculate_routes(candidate, st.session_state.get("storm", False), current_data_mode())
            route = routes.get("robust")
        if route:
            gusts, crosswinds = [], []
            for a, b in zip(route.nodes, route.nodes[1:]):
                weather = candidate_grid.weather(b)
                cross, _ = wind_components(weather["wind_speed"], weather["wind_direction"], bearing(a, b))
                gusts.append(weather["gust"])
                crosswinds.append(cross)
            mean_gust = float(np.mean(gusts)) if gusts else candidate_grid.weather(route.nodes[0])["gust"]
            mean_crosswind = float(np.mean(crosswinds)) if crosswinds else 0.0
            rows.append({
                "起飞时间 UTC": candidate_time,
                "平均风险": route.expected_risk,
                "风险标准差": route.risk_std,
                "风险区间下界": route.risk_interval[0],
                "风险区间上界": route.risk_interval[1],
                "鲁棒评分": route.expected_risk + task.get("uncertainty_weight", 4.0) * route.uncertainty_exposure,
                "阵风 m/s": mean_gust,
                "侧风 m/s": mean_crosswind,
                "阵风归一化": mean_gust / profile["gust_safe_mps"],
                "侧风归一化": mean_crosswind / profile["crosswind_safe_mps"],
                "可规划": True,
                "飞行分钟": route.duration_s / 60,
            })
        else:
            rows.append({
                "起飞时间 UTC": candidate_time, "平均风险": np.nan, "风险标准差": np.nan,
                "风险区间下界": np.nan, "风险区间上界": np.nan, "鲁棒评分": np.nan,
                "阵风 m/s": np.nan, "侧风 m/s": np.nan, "阵风归一化": np.nan,
                "侧风归一化": np.nan, "可规划": False, "飞行分钟": np.nan,
            })

frame = pd.DataFrame(rows)
valid = frame.dropna(subset=["平均风险"])
best_index = valid["鲁棒评分"].idxmin() if not valid.empty and semantics["recommendation_allowed"] else None

section_header("候选起飞时刻", "风险对比",
               "各时刻按起飞时的天气快照计算航线风险；时间统一为 UTC")
window_columns = st.columns(6)
for index, (column, (_, row)) in enumerate(zip(window_columns, frame.iterrows())):
    with column:
        if np.isfinite(row["平均风险"]):
            level, _ = risk_level(row["平均风险"])
            window_card(pd.Timestamp(row["起飞时间 UTC"]).strftime("%H:%M"), level, row["平均风险"],
                        best=frame.index[index] == best_index)
        else:
            empty_state("无可用结果", pd.Timestamp(row["起飞时间 UTC"]).strftime("%H:%M"))

if best_index is not None:
    best = frame.loc[best_index]
    info_banner(
        "最低综合评分时刻",
        f" {best['起飞时间 UTC']:%Y-%m-%d %H:%M UTC} · 平均风险评分 {best['平均风险']:.3f} · "
        f"风险评分标准差 {best['风险标准差']:.3f}",
        "success",
    )

chart_column, metric_column = st.columns([7, 3], gap="large")
with chart_column:
    section_header("气象与风险随时间变化", "评分与机型阈值")
    if not valid.empty:
        st.plotly_chart(flight_window_chart(frame), width="stretch")
    else:
        empty_state("六个候选时刻均无可行航线", "请调整任务时间、端点或机型参数。")
with metric_column:
    section_header("时刻选择结果", "候选方案")
    if best_index is not None:
        metric_card("平均风险评分", f"{best['平均风险']:.3f}", note="航线平均风险评分")
        metrics = st.columns(2)
        with metrics[0]:
            metric_card("阵风", f"{best['阵风 m/s']:.1f}", "m/s", tone="warning")
        with metrics[1]:
            metric_card("侧风", f"{best['侧风 m/s']:.1f}", "m/s", tone="warning")
        metric_card("预计航时", f"{best['飞行分钟']:.1f}", "min", tone="success")
    else:
        empty_state("候选时刻对比", "本页展示逐时风险；联合选择时间与高度，请打开“任务方案优化”。")

with st.expander("各起飞时刻详细指标", expanded=False):
    display = frame.drop(columns=["阵风归一化", "侧风归一化"]).copy()
    st.dataframe(display.style.format({
        "平均风险": "{:.3f}", "风险标准差": "{:.3f}", "风险区间下界": "{:.3f}",
        "风险区间上界": "{:.3f}", "鲁棒评分": "{:.3f}", "阵风 m/s": "{:.1f}",
        "侧风 m/s": "{:.1f}", "飞行分钟": "{:.1f}",
    }), hide_index=True, width="stretch")

st.caption(
    "Window score = 平均风险评分 + uncertainty weight × local uncertainty exposure. "
    "本页各航线使用起飞时刻的天气快照。"
)
