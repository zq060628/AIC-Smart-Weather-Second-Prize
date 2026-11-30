"""Distance-weighted contribution decomposition (not SHAP)."""
import math
from src.risk.probabilistic import RiskEvaluator
from src.utils.geo import bearing

FACTOR_NAMES = dict(wind="风速", crosswind="侧风", gust="阵风", rain="降水", visibility="能见度")


def explain_route(grid, route, profile, weights, critical=.85):
    evaluator = RiskEvaluator(grid, profile, weights, critical)
    totals = {key: 0. for key in weights}
    segments = []
    distance = 0.
    for index, (a, b) in enumerate(zip(route.nodes, route.nodes[1:])):
        heading, length = bearing(a, b), math.dist(a, b) * grid.cell_size_m
        surface = evaluator.surface(heading)
        contributions = {k: float((grid.sample(v, a) + grid.sample(v, b)) / 2) for k, v in surface["contributions"].items()}
        score = sum(contributions.values())
        for key, value in contributions.items():
            totals[key] += value * length
        distance += length
        weather_a, weather_b = grid.weather(a), grid.weather(b)
        cross = max(abs(w["wind_speed"] * math.sin(math.radians(w["wind_direction"] - heading))) for w in (weather_a, weather_b))
        segments.append(dict(index=index, start=a, end=b, heading_deg=heading, distance_m=length,
                             expected_risk=score, contributions=contributions,
                             shares={k: v / score if score else 0 for k, v in contributions.items()},
                             crosswind_mps=cross, gust_mps=max(weather_a["gust"], weather_b["gust"]),
                             dominant_factor=max(contributions, key=contributions.get)))
    if distance:
        totals = {k: v / distance for k, v in totals.items()}
    else:
        totals = {k: float(grid.sample(v, route.nodes[0])) for k, v in evaluator.surface(0)["contributions"].items()}
    score = sum(totals.values())
    return dict(expected_risk=score, contributions=totals, shares={k: v / score if score else 0 for k, v in totals.items()},
                segments=segments, highest_risk_segment=max(segments, key=lambda s: s["expected_risk"]) if segments else None)


def compare_explanations(before, after):
    delta = {key: before["contributions"][key] - after["contributions"][key] for key in before["contributions"]}
    change = before["expected_risk"] - after["expected_risk"]
    factor = max(delta, key=delta.get)
    base = before["contributions"][factor]
    decrease = delta[factor] / base * 100 if base > 0 else None
    if change > 1e-9:
        narrative = f"推荐路线的预计平均风险下降 {change:.3f}；{FACTOR_NAMES[factor]}加权贡献下降 {decrease:.1f}%，是主要下降来源。"
    elif change < -1e-9:
        narrative = f"新路线预计平均风险增加 {-change:.3f}；本次调整没有取得预计风险下降，应同时检查距离、不确定性及约束。"
    else:
        narrative = "两条路线预计平均风险基本相同。"
    return dict(contribution_reductions=delta, risk_reduction=change, main_factor=factor, narrative=narrative)
