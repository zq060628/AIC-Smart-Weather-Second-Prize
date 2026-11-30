import pandas as pd
import streamlit as st
import plotly.graph_objects as go
from app.common import title, context, _real_grid, available_hours, ROOT
from src.planner.mission_optimizer import optimize_candidates

title("任务方案优化", "在同一决策时刻，联合比较起飞时间、飞行高度与路线")
if st.session_state.get("data_mode") != "REAL_HISTORICAL":
    st.info("请选择历史回放，使用已有历史预报与气象校正结果。")
    st.stop()
config, task, profile, grid = context()

controls = st.columns(3)
with controls[0]:
    horizon = st.selectbox("允许等待窗口（小时）", [1, 2, 3, 6], index=3)
with controls[1]:
    delay_penalty = st.slider("每等待1小时的代价", 0., .2, .02, .01)
with controls[2]:
    uncertainty_weight = st.slider("不确定性规避", 0., 5., 1., .25)
altitudes = st.multiselect("允许的飞行高度（m）", [60, 80, 100, 120], default=[60, 80, 100, 120])
if not altitudes:
    st.info("请选择至少一个允许的高度。")
    st.stop()

@st.cache_data(show_spinner=False, max_entries=24)
def search(task, horizon, delay_penalty, uncertainty_weight, altitudes):
    initial = _real_grid(dict(task, optimized=True))
    return optimize_candidates(lambda altitude, hour: _real_grid(dict(task, height=altitude, hour=hour, optimized=True)),
        task["start"], task["goal"], profile, config["risk"]["weights"], initial.valid_time,
        [hour for hour in available_hours("REAL_HISTORICAL") if task["hour"] <= hour < task["hour"]+horizon], altitudes=altitudes,
        delay_penalty=delay_penalty, uncertainty_weight=uncertainty_weight,
        route_risk_weight=task['risk_weight'], route_uncertainty_weight=task.get('uncertainty_weight',4.),
        energy_weight=config['planner']['energy_weight'], critical=config['risk']['critical'])

with st.spinner("计算候选任务方案…"):
    result = search(task, horizon, delay_penalty, uncertainty_weight, altitudes)

best = result["best"]
cols = st.columns(3)
cols[0].metric("候选方案", result["candidate_count"])
cols[1].metric("满足预测约束", result["feasible_count"])
cols[2].metric("共同决策时刻 UTC", pd.Timestamp(result["decision_time"]).strftime("%m-%d %H:%M"))
if best:
    st.success(f"推荐候选：{best['altitude_m']} m · {pd.Timestamp(best['valid_time']):%m-%d %H:%M UTC} · "
               f"期望风险 {best['expected_risk']:.3f} · 预计航时 {best['duration_s']/60:.1f} 分钟")
    def apply_best():
        st.session_state.task = dict(task, height=best["altitude_m"], hour=best["hour"], optimized=True,
                                    decision_time=result["decision_time"])
        st.session_state.optimized_planning = True
        st.session_state.storm = False
        st.session_state.pop("dynamic_result", None)
    if st.button("应用方案并查看航线", type="primary", on_click=apply_best):
        st.switch_page(ROOT / "app/pages/01_task_planning.py")
else:
    st.info("当前窗口内没有满足所选机型预测约束的方案，可调整任务时间或端点。")
frame = pd.DataFrame(result["candidates"])
matrix = frame.pivot(index="altitude_m", columns="hour", values="score")
chart = go.Figure(go.Heatmap(z=matrix.to_numpy(dtype=float), x=matrix.columns, y=matrix.index,
    colorscale="Tealgrn_r", colorbar=dict(title="综合代价"),
    hovertemplate="T+%{x}小时 · %{y} m<br>综合代价 %{z:.3f}<extra></extra>"))
if best:
    chart.add_trace(go.Scatter(x=[best["hour"]],y=[best["altitude_m"]],mode="markers",name="推荐候选",
        marker=dict(symbol="star",size=20,color="#ffbc42",line=dict(color="white",width=1))))
chart.update_layout(height=330,xaxis_title="起始时刻后的小时数",yaxis_title="固定飞行高度（m）",
    margin=dict(l=40,r=30,t=15,b=35),template="plotly_dark")
st.plotly_chart(chart,width="stretch")
display = frame.copy()
for name in ("expected_risk", "uncertainty", "distance_m", "duration_s"):
    if name not in display:
        display[name] = float("nan")
display["distance_km"] = display.distance_m / 1000
display["duration_min"] = display.duration_s / 60
display = display[["hour", "altitude_m", "feasible", "score", "expected_risk", "uncertainty", "distance_km", "duration_min", "reason"]]
display = display.rename(columns={"hour":"时间偏移h","altitude_m":"高度m","feasible":"可行","score":"综合代价",
    "expected_risk":"期望风险","uncertainty":"不确定性","reason":"说明","distance_km":"距离km","duration_min":"航时min"})
st.dataframe(display, hide_index=True, width="stretch", column_config={
    name: st.column_config.NumberColumn(format="%.3f" if name in ["综合代价", "期望风险", "不确定性"] else "%.1f")
    for name in ["综合代价", "期望风险", "不确定性", "距离km", "航时min"]})
st.download_button("导出全部候选CSV", frame.to_csv(index=False).encode("utf-8-sig"), "mission_candidates.csv", "text/csv")
with st.expander("目标函数与数据说明"):
    st.write("综合代价 = 期望风险 + 不确定性权重 × 不确定性暴露 + 每小时等待代价 × 等待小时数。")
    st.write("决策时刻为最早候选起飞时刻；候选预报的可用时间须早于或等于决策时刻。历史预报按提前 24 小时计算可用时间。")
    st.caption("每条航线保持固定高度；在 60、80、100、120 米候选高度中选择任务方案。")
