from src.planner.astar import astar, summarize
from src.risk.risk_fusion import assess
from src.utils.geo import bearing
from src.risk.envelope import physical_exceedance


def replan(grid, route, current_index, profile, weights, threshold=.45, probability_threshold=.25, **kwargs):
    if not 0 <= current_index < len(route.nodes):
        raise ValueError("当前位置索引越界")
    remaining = route.nodes[current_index:]
    critical = kwargs.get("critical", .85)
    updated = summarize(grid, remaining, profile, weights, route.mode, critical=critical)
    blocked = any(p in grid.blocked for p in remaining)
    if kwargs.get("enforce_physical_limits", False):
        for a, b in zip(remaining, remaining[1:]):
            blocked |= any(physical_exceedance(grid.weather(p), bearing(a, b), profile) for p in (a, b))
    for a, b in zip(remaining, remaining[1:]):
        if a[0] != b[0] and a[1] != b[1]:
            sides = [(a[0], b[1]), (b[0], a[1])]
            blocked |= any(p in grid.blocked or assess(grid.weather(p), bearing(a, b), profile, weights)["score"] >= critical for p in sides)
    # Robust mode also reacts to expected risk and local probability exposure.
    uncertain = route.mode == "robust" and (updated.expected_risk > threshold or updated.probability_exposure > probability_threshold)
    triggered = blocked or updated.risk > threshold or updated.max_risk >= critical or uncertain
    if triggered:
        return astar(grid, remaining[0], remaining[-1], profile, weights, mode=route.mode, **kwargs), True
    return updated, False
