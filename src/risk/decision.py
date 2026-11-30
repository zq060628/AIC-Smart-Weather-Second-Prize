"""Noncompensatory checks against the declared prototype vehicle envelope.

These checks neither certify airworthiness nor turn assumed inputs into observations.
"""
import math
from src.risk.crosswind import wind_components
from src.utils.geo import bearing


def assess_route_decision(grid, route, profile, data_mode):
    reasons, breaches = [], set()
    if route is None or not route.feasible:
        reasons.append("没有满足规划约束的路线")
    if route is not None:
        pairs = list(zip(route.nodes, route.nodes[1:])) or [(route.nodes[0], route.nodes[0])]
        for a, b in pairs:
            heading = bearing(a, b)
            # Include the interior of long/direct segments, at <= 1/4 cell intervals.
            count = max(1, math.ceil(math.dist(a, b) * 4))
            for i in range(count + 1):
                node = tuple(a[k] + (b[k] - a[k]) * i / count for k in (0, 1))
                w = grid.weather(node)
                cross, _ = wind_components(w["wind_speed"], w["wind_direction"], heading)
                for name, value, limit in [
                    ("风速", w["wind_speed"], profile["wind_safe_mps"]),
                    ("侧风", cross, profile["crosswind_safe_mps"]),
                    ("阵风", w["gust"], profile["gust_safe_mps"]),
                    ("降水", w["rain"], profile["rain_safe_mm_h"]),
                ]:
                    if value > limit:
                        breaches.add(name)
                if w["visibility"] < profile["visibility_safe_m"]:
                    breaches.add("能见度")
        if breaches:
            reasons.append("超出所选演示机型阈值：" + "、".join(sorted(breaches)))
    if reasons:
        status = "REJECT"
    elif data_mode == "DEMO_SYNTHETIC":
        status = "DEMO_ONLY"
    else:
        status = "REVIEW_REQUIRED"
    if data_mode in {"REAL_HISTORICAL", "LOCALIZED_EXPERIMENTAL"}:
        reasons.append("预报能见度为 10000 m 假设，无法据此确认能见度条件")
    if data_mode == "LOCALIZED_EXPERIMENTAL":
        reasons.append("局地风场为模型辅助实验，缺少独立局地观测")
    reasons.append("机型参数尚未经过真实设备标定；结果用于研究原型")
    return {"status": status, "operational_clearance": False,
            "physical_thresholds_passed": route is not None and route.feasible and not breaches,
            "violations": sorted(breaches), "reasons": reasons}
