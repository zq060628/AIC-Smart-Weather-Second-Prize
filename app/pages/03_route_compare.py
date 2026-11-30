import json

import streamlit as st

from app.common import (
    calculate_routes,
    context,
    current_data_mode,
    plot_grid,
    recommended_route_key,
    route_table,
    routes_diverge,
    title,
)
from app.ui.charts import route_comparison_chart, route_risk_profile
from app.ui.components import empty_state, info_banner, route_card, section_header
from src.data.demo import demo_grid
from src.planner.astar import NoRouteError, summarize
from src.planner.dynamic_planner import replan
from src.risk.explainability import FACTOR_NAMES, compare_explanations, explain_route


title("航线对比与动态决策", "在统一约束下比较四种方法，并检查天气变化后的剩余航线")
config, task, profile, grid = context()
weights = config["risk"]["weights"]
routes, errors = calculate_routes(task, st.session_state.get("storm", False))
recommended_key = recommended_route_key(routes)
diverged = routes_diverge(routes)

section_header("候选航线对比", "规划结果",
               "直飞对照 / 最短路径 / 气象优化 / 稳健规划")
columns = st.columns(4)
unsafe_threshold = config["risk"].get("threshold", config["risk"]["critical"])
for column, key in zip(columns, ["direct", "shortest", "weather", "robust"]):
    with column:
        current = routes.get(key)
        unsafe = None
        if current:
            segments = explain_route(grid, current, profile, weights)["segments"]
            unsafe = sum(segment["expected_risk"] > unsafe_threshold for segment in segments) / len(segments) if segments else 0.0
        route_card(key, current, recommended=diverged and key == recommended_key, unsafe_ratio=unsafe)

if current_data_mode() == "REAL_HISTORICAL" and all(k in routes for k in ("shortest", "weather", "robust")) and not diverged:
    info_banner(
        "候选路径重合",
        " 当前任务的最短路径、气象优化与稳健规划经过相同网格。",
        "warning",
    )
elif diverged:
    info_banner("候选路径不同",
                " 推荐路线按风险与不确定性综合评分从可行方案中选择。", "success")

for error in errors.values():
    st.error(f"无可行航线 · {error}")

map_column, profile_column = st.columns([3, 2], gap="large")
with map_column:
    section_header("航线叠加图", "空间分布")
    if routes:
        plot_grid(grid, profile, weights, routes, variable="expected")
    else:
        empty_state("无可行航线", "请调整端点、时间或机型参数后重新生成。")
with profile_column:
    section_header("风险与航程对比", "航线指标")
    if routes:
        st.plotly_chart(route_comparison_chart(routes), width="stretch")
        st.plotly_chart(route_risk_profile(grid, routes, profile, weights, unsafe_threshold),
                        width="stretch")

with st.expander("各航线详细指标", expanded=False):
    st.dataframe(route_table(routes), hide_index=True, width="stretch")
    st.download_button(
        "导出航线 JSON",
        json.dumps({
            "data_mode": current_data_mode(),
            "source": grid.source,
            "routes": {key: route.to_dict() for key, route in routes.items()},
        }),
        "routes.json",
    )
    st.caption("直飞对照连接起终点；最短路径在可通行网格上搜索最短航程。")

section_header("剩余航线检查", "气象变化",
               "模拟演示支持西侧阵风增强事件")
if "robust" in routes:
    with st.expander("当前位置与路线调整", expanded=False):
        remaining_segments = len(routes["robust"].nodes) - 1
        index = st.slider("无人机当前位置（推荐航线节点序号）", 0, remaining_segments, 0) if remaining_segments > 0 else 0
        if remaining_segments == 0:
            st.info("起点与终点重合，当前任务没有待飞航段。")
        if current_data_mode() != "DEMO_SYNTHETIC":
            st.caption("切换至“模拟演示”可添加阵风事件；历史任务更新请使用“气象任务工作台”的“稳定重规划”。")
        if st.button(
            "模拟西侧阵风增强并检查剩余航线",
            disabled=remaining_segments == 0 or st.session_state.get("storm", False) or current_data_mode() != "DEMO_SYNTHETIC",
            type="primary",
        ):
            remaining = routes["robust"].nodes[index:]
            before = summarize(grid, remaining, profile, weights, "robust")
            before_explain = explain_route(grid, before, profile, weights)
            updated_grid = demo_grid(config["demo"], task["height"], task["hour"], storm=True)
            old_updated = summarize(updated_grid, remaining, profile, weights, "robust")
            updated_explain = explain_route(updated_grid, old_updated, profile, weights)
            payload = dict(
                before=before,
                old_updated=old_updated,
                before_explain=before_explain,
                updated_explain=updated_explain,
                result=None,
                error=None,
            )
            try:
                result, triggered = replan(
                    updated_grid,
                    routes["robust"],
                    index,
                    profile,
                    weights,
                    threshold=config["planner"]["replan_threshold"],
                    probability_threshold=config["planner"]["replan_probability"],
                    critical=config["risk"]["critical"],
                    risk_weight=task["risk_weight"],
                    uncertainty_weight=task.get("uncertainty_weight", 4.0),
                )
                payload.update(
                    result=result,
                    triggered=triggered,
                    after_explain=explain_route(updated_grid, result, profile, weights),
                )
            except NoRouteError as error:
                payload["error"] = str(error)
            st.session_state.dynamic_result = payload
            st.session_state.storm = True
            st.rerun()

if st.session_state.get("storm", False) and st.button("恢复更新前天气"):
    st.session_state.storm = False
    st.session_state.pop("dynamic_result", None)
    st.rerun()

if "dynamic_result" in st.session_state:
    event = st.session_state.dynamic_result
    section_header("阵风事件前后对比", "调整结果")
    event_columns = st.columns(2)
    with event_columns[0]:
        from app.ui.components import metric_card
        metric_card("更新前平均风险", f"{event['before'].expected_risk:.3f}", note="平均风险评分")
    with event_columns[1]:
        metric_card("原路线在新天气下的风险", f"{event['old_updated'].expected_risk:.3f}",
                    note=f"Δ {event['old_updated'].expected_risk - event['before'].expected_risk:+.3f}",
                    tone="warning")
    increases = {
        FACTOR_NAMES[key]: event["updated_explain"]["contributions"][key] - value
        for key, value in event["before_explain"]["contributions"].items()
    }
    st.write("天气变化引起的风险贡献增量", increases)
    if event["error"]:
        st.error(f"检查已触发，但当前没有可行剩余路线：{event['error']}")
    else:
        info_banner("已重新规划" if event["triggered"] else "保持原路线",
                    " 已依据既定阈值检查剩余路线。", "success" if event["triggered"] else "info")
        comparison = compare_explanations(event["updated_explain"], event["after_explain"])
        st.write(f"平均风险评分下降量：{comparison['risk_reduction']:+.3f}（正值表示下降，负值表示增加）。")
        plot_grid(grid, profile, weights, {"updated-original": event["old_updated"], "robust": event["result"]})
