import math
from src.planner.astar import NoRouteError, summarize, astar
from src.risk.probabilistic import RiskEvaluator
from src.risk.envelope import physical_exceedance
from src.utils.geo import bearing

METHODS = ("direct", "shortest", "weather", "robust")


def intersects_cell(start, goal, cell):
    """Slab intersection against the closed square of a no-fly grid cell."""
    low, high = 0., 1.
    for axis in (0, 1):
        delta = goal[axis] - start[axis]
        left, right = cell[axis] - .5, cell[axis] + .5
        if delta == 0:
            if not left <= start[axis] <= right:
                return False
        else:
            a, b = sorted(((left - start[axis]) / delta, (right - start[axis]) / delta))
            low, high = max(low, a), min(high, b)
            if low > high:
                return False
    return True


def direct_route(grid, start, goal, profile, weights, critical=.85, evaluator=None, enforce_physical_limits=False):
    if not grid.contains(start) or not grid.contains(goal):
        raise NoRouteError("直飞基线端点超出网格")
    count = max(1, math.ceil(math.dist(start, goal) * 4))
    nodes = [tuple(start[a] + (goal[a] - start[a]) * i / count for a in (0, 1)) for i in range(count + 1)]
    if start == goal:
        nodes = [tuple(start)]
    route = summarize(grid, nodes, profile, weights, "direct", evaluator, critical)
    blocked = any(intersects_cell(start, goal, cell) for cell in grid.blocked)
    route.feasible = not blocked and route.max_risk < critical
    route.reason = "直线穿越禁飞区" if blocked else "直线超过硬风险阈值" if route.max_risk >= critical else ""
    if enforce_physical_limits and any(physical_exceedance(grid.weather(node), bearing(start, goal), profile) for node in nodes):
        route.feasible = False
        route.reason = "直线超出所选机型单项气象阈值"
    return route


def compare_routes(grid, start, goal, profile, weights, critical=.85, **kwargs):
    evaluator = RiskEvaluator(grid, profile, weights, critical)
    routes, failures = {}, {}
    for method in METHODS:
        try:
            if method == "direct":
                routes[method] = direct_route(grid, start, goal, profile, weights, critical, evaluator,
                                              kwargs.get("enforce_physical_limits", False))
            else:
                routes[method] = astar(grid, start, goal, profile, weights, method, critical, evaluator=evaluator, **kwargs)
        except NoRouteError as error:
            failures[method] = str(error)
    return routes, failures
