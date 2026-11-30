import pandas as pd
import streamlit as st

from app.common import calculate_routes, context, current_data_mode, plot_grid, title
from app.ui.charts import before_after_chart, contribution_chart
from app.ui.components import empty_state, info_banner, metric_card, risk_card, section_header
from src.risk.explainability import FACTOR_NAMES, compare_explanations, explain_route
from src.risk.probabilistic import RiskEvaluator


title("风险解释", "任务级贡献、最高风险航段与路线调整前后的三级解释")
config, task, profile, grid = context()
weights = config["risk"]["weights"]
routes, errors = calculate_routes(task, st.session_state.get("storm", False))
route = routes.get("robust")

if not route:
    empty_state("暂无可解释路线", errors.get("robust", "当前约束下未返回稳健规划路线。"))
    st.stop()

explanation = explain_route(grid, route, profile, weights)
section_header("任务风险分解", "各气象因素贡献",
               "按风速、侧风、阵风、降水、能见度分解距离加权风险")
summary_column, contribution_column = st.columns([2, 3], gap="large")
with summary_column:
    risk_card(route.expected_risk, route.risk_interval[0], route.risk_interval[1],
              route.high_risk_probability, "任务风险")
    st.caption("区间与超阈频率来自合成残差采样。" if current_data_mode() == "DEMO_SYNTHETIC"
               else "区间与超阈频率来自 验证集校准的残差采样。")
with contribution_column:
    labels = [FACTOR_NAMES[key] for key in weights]
    shares = [explanation["shares"][key] for key in weights]
    st.plotly_chart(contribution_chart(labels, shares), width="stretch")

section_header("关键航段", "沿途风险",
               "定位当前路线中风险最高的航段")
highest = explanation["highest_risk_segment"]
map_column, detail_column = st.columns([7, 3], gap="large")
with map_column:
    plot_grid(grid, profile, weights, {"robust": route}, variable="expected",
              highlights=[highest] if highest else [])
with detail_column:
    if highest:
        weather = grid.weather(highest["end"])
        evaluator = RiskEvaluator(grid, profile, weights, config["risk"]["critical"])
        uncertainty = evaluator.node(highest["end"], highest["heading_deg"])["std"]
        metric_card("航段", f"#{highest['index']}", note=f"{highest['start']} → {highest['end']}")
        metric_card("航段风险", f"{highest['expected_risk']:.3f}",
                    note=f"航向 {highest['heading_deg']:.0f}°", tone="critical")
        weather_columns = st.columns(2)
        with weather_columns[0]:
            metric_card("风速", f"{weather['wind_speed']:.1f}", "m/s")
            metric_card("阵风", f"{highest['gust_mps']:.1f}", "m/s", tone="warning")
            metric_card("降水", f"{weather['rain']:.2f}", "mm/h")
        with weather_columns[1]:
            metric_card("侧风", f"{highest['crosswind_mps']:.1f}", "m/s", tone="warning")
            metric_card("能见度", f"{weather['visibility']/1000:.1f}", "km")
            metric_card("风险标准差", f"{uncertainty:.3f}", note="风险评分 σ")
        info_banner("主要因素", f" {FACTOR_NAMES[highest['dominant_factor']]}", "warning")
    else:
        empty_state("没有待飞航段", "起点与终点重合。")

section_header("路线调整前后", "风险贡献对比",
               "最短路径与稳健规划的各因素贡献对比")
if "shortest" in routes:
    before = explain_route(grid, routes["shortest"], profile, weights)
    same_path = routes["shortest"].nodes == route.nodes
    if same_path:
        message = ("当前历史气象场下，两种方法返回相同路线。"
                   if current_data_mode() == "REAL_HISTORICAL"
                   else "当前气象场下，两种方法返回相同路线。")
        info_banner("路线一致", f" {message}", "warning")
    else:
        comparison = compare_explanations(before, explanation)
        info_banner("风险评分变化", f" 最短路径 {before['expected_risk']:.3f} → 稳健规划 {explanation['expected_risk']:.3f}；下降量 {comparison['risk_reduction']:+.3f}。", "info")
    labels = [FACTOR_NAMES[key] for key in weights]
    st.plotly_chart(
        before_after_chart(
            labels,
            [before["contributions"][key] for key in weights],
            [explanation["contributions"][key] for key in weights],
        ),
        width="stretch",
    )
    with st.expander("贡献数值", expanded=False):
        st.dataframe(pd.DataFrame([
            {
                "气象因素": FACTOR_NAMES[key],
                "最短路径贡献": before["contributions"][key],
                "稳健规划贡献": explanation["contributions"][key],
                "贡献差值": before["contributions"][key] - explanation["contributions"][key],
            }
            for key in weights
        ]).style.format(precision=4), hide_index=True, width="stretch")
else:
    empty_state("暂无对比路线", "当前约束下未返回可行的最短路径。")



