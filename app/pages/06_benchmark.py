import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.common import current_data_mode, presentation_mode, title
from app.ui.components import info_banner, metric_card, render_limitations, section_header
from app.ui.theme import COLORS, ROUTE_COLORS, plotly_layout
from src.utils.config import ROOT


title("验证与回测", "比较历史预报误差、航线风险与任务完成情况")
real_output = ROOT / "outputs" / "real" / "benchmark"
model_output = ROOT / "outputs" / "real" / "models"
quality_path = ROOT / "data" / "processed" / "paired" / "data_quality_report.json"
manifest = json.loads((real_output / "manifest.json").read_text(encoding="utf-8"))
quality = json.loads(quality_path.read_text(encoding="utf-8"))
summary = pd.read_csv(real_output / "summary.csv")
paired = pd.read_csv(real_output / "paired_summary.csv")
model_manifest = json.loads((model_output / "manifest.json").read_text(encoding="utf-8"))
models = pd.read_csv(model_output / "model_comparison.csv")
cases = pd.read_csv(real_output / "cases.csv")

section_header("历史回测", "固定测试集",
               f"{manifest['date_range']['start']} → {manifest['date_range']['end']} · 06:00 UTC")
top = st.columns(5)
with top[0]:
    metric_card("气象记录数", f"{quality['total_rows']:,}", note="9 个位置 × 8,760 小时 × 4 个高度")
with top[1]:
    metric_card("任务场景数", f"{manifest['scene_count']}", note="30 天 × 4 个高度")
with top[2]:
    metric_card("航线记录数", f"{manifest['method_rows']}", note="每个场景四种方法")
with top[3]:
    metric_card("路径可行", f"{summary.feasibility_rate.min():.0%}", note="各方法的最低可行率", tone="success")
with top[4]:
    metric_card("路径差异率", "0%", note="区域预报回测", tone="warning")

info_banner(
    "0% 路径差异率",
    " 原始区域预报的 120 个回测场景中，最短路径、气象优化与稳健规划的路径均相同。",
    "warning",
)

integrity_column, model_column = st.columns([1, 1], gap="large")
with integrity_column:
    section_header("数据质量", "统计口径")
    audit = st.columns(2)
    with audit[0]:
        metric_card("规划与评价资料", "分别读取", note="航线确定后读取评价资料", tone="success")
        metric_card("重复记录数", f"{quality['duplicated_timestamps']}", note="按时间、位置、高度识别", tone="success")
    with audit[1]:
        metric_card("数据分区间隔", "24 h", note="训练集、验证集、测试集之间", tone="success")
        metric_card("参考数据扰动检查", "通过", note="改变参考数据后，规划路径保持一致", tone="success")
    st.caption("预报可用时间按有效时间前 24 小时计算。")

with model_column:
    section_header("预报误差对比", "验证集选型",
                   f"选用模型：{'原始预报' if model_manifest['selected_model']=='raw' else model_manifest['selected_model']}")
    ordered = models.sort_values("validation_normalized_mae", ascending=True)
    fig = go.Figure(go.Bar(
        x=ordered.validation_normalized_mae,
        y=ordered.model.str.replace("_", " ").str.title(),
        orientation="h",
        marker_color=[COLORS["primary"] if model == "raw" else COLORS["secondary"] for model in ordered.model],
        text=["验证集选用" if model == "raw" else f"{score:.3f}"
              for model, score in zip(ordered.model, ordered.validation_normalized_mae)],
        textposition="outside",
        hovertemplate="%{y}<br>验证集归一化平均绝对误差 %{x:.3f}<extra></extra>",
    ))
    fig.add_vline(x=1, line_dash="dot", line_color=COLORS["muted"])
    fig.update_layout(**plotly_layout("五种预报方案", 340,
        xaxis=dict(title="验证集归一化平均绝对误差（越低越好）", gridcolor=COLORS["grid"]),
        yaxis=dict(autorange="reversed", gridcolor="rgba(0,0,0,0)"), showlegend=False))
    st.plotly_chart(fig, width="stretch")
    st.caption('MAE 为平均绝对误差；归一化误差以原始预报为 1。')
    st.caption("本组实验根据验证集误差选择原始预报方案，测试集用于评价。")

section_header("航线指标对比", "四种方法",
               "按参考气象评价已生成的航线")
route_names = {"direct": "直飞对照", "shortest": "最短路径", "weather": "气象优化", "robust": "稳健规划"}
route_fig = go.Figure()
route_fig.add_trace(go.Bar(
    x=[route_names[m] for m in summary.method],
    y=summary.mean_reference_risk_mean,
    name="参考气象平均风险",
    marker_color=[ROUTE_COLORS[m] for m in summary.method],
    hovertemplate="%{x}<br>参考气象平均风险 %{y:.4f}<extra></extra>",
))
route_fig.add_trace(go.Scatter(
    x=[route_names[m] for m in summary.method],
    y=summary.route_distance_km_mean,
    name="航程（km）",
    mode="lines+markers",
    yaxis="y2",
    line=dict(color=COLORS["text"], width=2),
))
route_fig.update_layout(**plotly_layout("30 天航线回测指标", 350,
    yaxis=dict(title="参考气象平均风险", gridcolor=COLORS["grid"]),
    yaxis2=dict(title="航程（km）", overlaying="y", side="right", showgrid=False),
    xaxis=dict(gridcolor="rgba(0,0,0,0)"), barmode="group"))
st.plotly_chart(route_fig, width="stretch")

compact = summary[[
    "method", "scene_count", "feasibility_rate", "route_distance_km_mean",
    "mean_reference_risk_mean", "max_reference_risk_mean", "unsafe_segment_ratio_mean",
    "uncertainty_mean",
]].rename(columns={
    "method": "方案", "scene_count": "场景数", "feasibility_rate": "可行率",
    "route_distance_km_mean": "航程（km）", "mean_reference_risk_mean": "参考气象平均风险",
    "max_reference_risk_mean": "参考气象最高点风险", "unsafe_segment_ratio_mean": "评分超阈航段占比",
    "uncertainty_mean": "风险评分标准差",
})
compact['方案']=compact['方案'].map(route_names)
st.dataframe(compact.style.format({
    "可行率": "{:.0%}", "航程（km）": "{:.2f}", "参考气象平均风险": "{:.4f}",
    "参考气象最高点风险": "{:.4f}", "评分超阈航段占比": "{:.1%}", "风险评分标准差": "{:.4f}",
}), hide_index=True, width="stretch")

section_header("数据与参数", "实验设置")
render_limitations([
    "气象输入：区域预报网格。",
    "预报可用时间：有效时间前 24 小时。",
    "ERA5 120米风场由10米、100米风矢量外推。",
    "预报能见度输入采用10,000米假设值。",
    "评价资料：ERA5 气象数据与 ZSHC 站点能见度。",
    "采用固定高度、起飞时刻的天气快照。",
])

if current_data_mode() == "LOCALIZED_EXPERIMENTAL":
    spatial_output = ROOT / "outputs" / "spatial" / "benchmark"
    if (spatial_output / "manifest.json").exists():
        spatial_manifest = json.loads((spatial_output / "manifest.json").read_text(encoding="utf-8"))
        spatial_paired = pd.read_csv(spatial_output / "paired_summary.csv")
        section_header("地形修正实验", "地形与地表修正",
                       "区域预报与地形修正结果分组展示")
        info_banner(
            "参数化气象场",
            " 预报场与参考场分别输入同一套地形修正模型。",
            "warning",
        )
        experiment_columns = st.columns(3)
        with experiment_columns[0]:
            metric_card("气象优化路径差异率", f"{spatial_paired.loc[spatial_paired.method == 'weather', 'differentiated_path_rate'].iloc[0]:.1%}",
                        note="59 / 120 个场景")
        with experiment_columns[1]:
            metric_card("稳健规划路径差异率", f"{spatial_paired.loc[spatial_paired.method == 'robust', 'differentiated_path_rate'].iloc[0]:.1%}",
                        note="71 / 120 个场景")
        with experiment_columns[2]:
            metric_card("局地气象生成方式", "参数化估计", note="区域预报结合地形、地表特征", tone="warning")
        with st.expander("地形修正实验配置", expanded=False):
            st.download_button('下载地形修正实验配置',json.dumps(spatial_manifest,ensure_ascii=False,indent=2),'spatial-experiment.json','application/json')

if not presentation_mode():
    with st.expander("全部实验记录", expanded=False):
        st.subheader("配对比较")
        st.dataframe(paired.style.format(precision=4), hide_index=True, width="stretch")
        st.subheader("480 条历史航线记录")
        st.dataframe(cases, hide_index=True, width="stretch")
        st.download_button("下载历史回测 CSV", cases.to_csv(index=False),
                           "real_benchmark_cases.csv", "text/csv")
        st.subheader("五种预报方案的测试集指标")
        st.dataframe(models.style.format(precision=4), hide_index=True, width="stretch")

    synthetic_output = ROOT / "outputs" / "benchmark"
    if (synthetic_output / "manifest.json").exists():
        with st.expander("模拟天气功能验证", expanded=False):
            synthetic_manifest = json.loads((synthetic_output / "manifest.json").read_text(encoding="utf-8"))
            st.download_button('下载模拟天气测试配置',json.dumps(synthetic_manifest,ensure_ascii=False,indent=2),'simulation-tests.json','application/json')
            st.caption("模拟天气测试覆盖航线生成、气象变化与路线更新。")

st.caption(
    "P(R > 阈值) 为风险评分采样超阈频率。"
)

review_output = ROOT / "outputs/review"
if (review_output / "manifest.json").exists():
    section_header("独立复算结果", "测试集指标")
    audit = pd.read_csv(review_output / "model_audit.csv")
    audit_manifest = json.loads((review_output / "manifest.json").read_text(encoding="utf-8"))
    st.dataframe(audit[audit.partition == "test"], hide_index=True, width="stretch")
    gust_ci = next(row for row in audit_manifest["confidence_intervals"]
                   if row["variable"] == "gust" and row["block_length_days"] == 7)
    low, high = gust_ci["improvement_pct_ci95"]
    st.caption(f"固定测试集复算，按7日移动块Bootstrap估计阵风MAE改善的95%区间：{low:.2f}%～{high:.2f}%。")
    st.dataframe(pd.DataFrame(audit_manifest["physical_audit"]), hide_index=True, width="stretch")
    st.info("原正式路线风险改善为0%。分别统计预报误差、路线风险、物理超限与任务可行性。")

optimized_output = ROOT / "outputs/optimized/summary.csv"
if optimized_output.exists():
    section_header("优化规划的四组消融", "气象校正与机型约束")
    ablation = pd.read_csv(optimized_output)
    st.dataframe(ablation[ablation.method == "robust"], hide_index=True, width="stretch")
    st.caption("120 个场景分别采用原始方案、机型限制、气象校正、气象校正与机型限制。统计可行场景数与参考气象超限场景数。")
joint_manifest = ROOT / "outputs/joint/manifest.json"
if joint_manifest.exists():
    section_header("起飞时刻与高度联合优化", "时间与高度组合")
    joint = json.loads(joint_manifest.read_text(encoding="utf-8"))
    st.dataframe(pd.DataFrame(joint["summary"]).drop(columns=["altitude_counts"]), hide_index=True, width="stretch")
    st.caption("同一共同决策时刻，从四个固定高度与六个起飞时刻择优；与固定80m任务按日期配对。")

