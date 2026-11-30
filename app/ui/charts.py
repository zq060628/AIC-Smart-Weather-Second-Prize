import math

import numpy as np
import plotly.graph_objects as go

from app.ui.theme import COLORS, ROUTE_COLORS, plotly_layout
from src.risk.probabilistic import RiskEvaluator
from src.utils.geo import bearing


def route_comparison_chart(routes):
    methods = [key for key in ["direct", "shortest", "weather", "robust"] if key in routes]
    names = {"direct": "直飞对照", "shortest": "最短路径", "weather": "气象优化", "robust": "稳健规划"}
    fig = go.Figure()
    distances = [routes[m].distance_m / 1000 for m in methods]
    fig.add_trace(go.Bar(name="平均风险评分", y=[names[m] for m in methods], x=[routes[m].expected_risk for m in methods],
                         orientation="h", marker_color=[ROUTE_COLORS[m] for m in methods], opacity=.92,
                         customdata=distances,
                         text=[f"{routes[m].expected_risk:.3f}" for m in methods], textposition="outside",
                         hovertemplate="%{y}<br>平均风险评分 %{x:.3f}<br>航程 %{customdata:.2f} km<extra></extra>"))
    fig.update_layout(**plotly_layout("风险与航程对比", 330,
        xaxis=dict(title="平均风险评分（悬停查看航程）", gridcolor=COLORS["grid"]),
        yaxis=dict(autorange="reversed", gridcolor="rgba(0,0,0,0)"), showlegend=False))
    return fig


def route_risk_profile(grid, routes, profile, weights, threshold):
    evaluator = RiskEvaluator(grid, profile, weights)
    fig = go.Figure()
    for method in ["shortest", "weather", "robust"]:
        route = routes.get(method)
        if not route or len(route.nodes) < 2:
            continue
        distance, values = [0.], []
        first_heading = bearing(route.nodes[0], route.nodes[1])
        values.append(evaluator.node(route.nodes[0], first_heading)["mean"])
        for a, b in zip(route.nodes, route.nodes[1:]):
            distance.append(distance[-1] + math.dist(a, b) * grid.cell_size_m / 1000)
            values.append(evaluator.node(b, bearing(a, b))["mean"])
        fig.add_trace(go.Scatter(x=distance, y=values, mode="lines", name={'shortest':'最短路径','weather':'气象优化','robust':'稳健规划'}[method],
                                 line=dict(color=ROUTE_COLORS[method], width=4 if method == "robust" else 2,
                                           dash="dash" if method == "shortest" else "solid"),
                                 hovertemplate="航程 %{x:.2f} km<br>风险评分 %{y:.3f}<extra></extra>"))
        peak = int(np.argmax(values))
        fig.add_trace(go.Scatter(x=[distance[peak]], y=[values[peak]], mode="markers", showlegend=False,
                                 marker=dict(color=ROUTE_COLORS[method], size=8)))
    fig.add_hline(y=threshold, line_dash="dot", line_color=COLORS["critical"],
                  annotation_text="评分阈值", annotation_position="top left")
    fig.update_layout(**plotly_layout("沿途风险评分", 330,
        xaxis=dict(title="累计航程（km）", gridcolor=COLORS["grid"]),
        yaxis=dict(title="平均风险评分", range=[0, 1], gridcolor=COLORS["grid"])))
    return fig


def risk_distribution(values):
    finite = np.asarray(values, dtype=float).ravel()
    fig = go.Figure(go.Histogram(x=finite, nbinsx=24, marker_color=COLORS["primary"], opacity=.78,
                                 hovertemplate="风险评分 %{x:.3f}<br>网格数 %{y}<extra></extra>"))
    fig.update_layout(**plotly_layout("区域风险评分分布", 260,
        xaxis=dict(title="风险评分", gridcolor=COLORS["grid"]),
        yaxis=dict(title="网格数量", gridcolor=COLORS["grid"]), showlegend=False))
    return fig


def flight_window_chart(frame):
    x = frame["起飞时间 UTC"]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=frame["风险区间上界"], mode="lines", line=dict(width=0), showlegend=False,
                             hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=frame["风险区间下界"], mode="lines", line=dict(width=0), fill="tonexty",
                             fillcolor="rgba(56,189,248,.13)", name="90%采样区间", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=frame["平均风险"], mode="lines+markers", name="平均风险评分",
                             line=dict(color=COLORS["primary"], width=3), marker=dict(size=8),
                             hovertemplate="%{x}<br>平均风险评分 %{y:.3f}<extra></extra>"))
    fig.add_trace(go.Scatter(x=x, y=frame["阵风归一化"], mode="lines", name="阵风 / 机型阈值",
                             line=dict(color=COLORS["warning"], width=2, dash="dot")))
    fig.add_trace(go.Scatter(x=x, y=frame["侧风归一化"], mode="lines", name="侧风 / 机型阈值",
                             line=dict(color=COLORS["high"], width=2, dash="dot")))
    fig.update_layout(**plotly_layout("起飞时刻风险对比", 370,
        xaxis=dict(title="起飞时间（UTC）", gridcolor=COLORS["grid"]),
        yaxis=dict(title="风险评分 / 气象值与阈值之比", gridcolor=COLORS["grid"])))
    return fig


def contribution_chart(labels, values, title="各气象因素的风险贡献"):
    order = np.argsort(values)
    fig = go.Figure(go.Bar(x=np.asarray(values)[order], y=np.asarray(labels)[order], orientation="h",
                           marker=dict(color=np.asarray(values)[order], colorscale=[[0, COLORS["secondary"]], [1, COLORS["high"]]],
                                       showscale=False),
                           text=[f"{v:.1%}" for v in np.asarray(values)[order]], textposition="outside",
                           hovertemplate="%{y}<br>占比 %{x:.1%}<extra></extra>"))
    fig.update_layout(**plotly_layout(title, 300,
        xaxis=dict(title="平均风险贡献占比", tickformat=".0%", gridcolor=COLORS["grid"]),
        yaxis=dict(gridcolor="rgba(0,0,0,0)"), showlegend=False))
    return fig


def before_after_chart(labels, before, after):
    fig = go.Figure()
    fig.add_trace(go.Bar(name="最短路径", y=labels, x=before, orientation="h", marker_color=ROUTE_COLORS["shortest"]))
    fig.add_trace(go.Bar(name="推荐路线", y=labels, x=after, orientation="h", marker_color=ROUTE_COLORS["robust"]))
    fig.update_layout(**plotly_layout("路线风险贡献对比", 320, barmode="group",
        xaxis=dict(title="按航程加权的风险贡献", gridcolor=COLORS["grid"]),
        yaxis=dict(gridcolor="rgba(0,0,0,0)")))
    return fig
