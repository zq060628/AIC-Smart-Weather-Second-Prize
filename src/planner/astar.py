from dataclasses import dataclass, asdict, field
import heapq
import math

from src.planner.energy_model import estimate_segment
from src.risk.risk_fusion import assess
from src.utils.geo import bearing
from src.risk.probabilistic import RiskEvaluator


class NoRouteError(ValueError):
    pass


@dataclass
class Route:
    nodes: list
    distance_m: float
    risk: float
    max_risk: float
    duration_s: float
    energy_wh: float
    mode: str
    expected_risk: float = 0.
    risk_std: float = 0.
    risk_interval: list = field(default_factory=list)
    high_risk_probability: float = 0.
    uncertainty_exposure: float = 0.
    probability_exposure: float = 0.
    feasible: bool = True
    reason: str = ""

    def to_dict(self):
        return asdict(self)


def edge_metrics(grid, a, b, profile, weights, evaluator=None):
    heading = bearing(a, b)
    distance = math.dist(a, b) * grid.cell_size_m
    if evaluator is None:
        ra = assess(grid.weather(a), heading, profile, weights)
        rb = assess(grid.weather(b), heading, profile, weights)
        risk_a, risk_b = ra["score"], rb["score"]
        headwind = (ra["headwind_mps"] + rb["headwind_mps"]) / 2
    else:
        surface = evaluator.surface(heading)["point"]
        risk_a, risk_b = float(grid.sample(surface, a)), float(grid.sample(surface, b))
        headwind = sum(float(grid.sample(grid.fields["wind_speed"], p)) * math.cos(math.radians(float(grid.sample(grid.fields["wind_direction"], p)) - heading)) for p in (a, b)) / 2
    seconds, energy = estimate_segment(distance, headwind, profile)
    return distance, (risk_a + risk_b) / 2, max(risk_a, risk_b), seconds, energy


def summarize(grid, nodes, profile, weights, mode="balanced", evaluator=None, critical=.85):
    evaluator = evaluator or RiskEvaluator(grid, profile, weights, critical)
    segments = [edge_metrics(grid, a, b, profile, weights, evaluator) for a, b in zip(nodes, nodes[1:])]
    if not segments:
        risk = assess(grid.weather(nodes[0]), 0, profile, weights)["score"]
        return Route(nodes, 0, risk, risk, 0, 0, mode, **evaluator.route_statistics(nodes))
    distance = sum(s[0] for s in segments)
    return Route(nodes, distance, sum(s[0] * s[1] for s in segments) / distance,
                 max(s[2] for s in segments), sum(s[3] for s in segments), sum(s[4] for s in segments), mode,
                 **evaluator.route_statistics(nodes))


def astar(grid, start, goal, profile, weights, mode="balanced", critical=.85,
          risk_weight=6., energy_weight=.3, time_weight=.2, uncertainty_weight=4.,
          uncertainty_measure="std", evaluator=None, enforce_physical_limits=False):
    """Snapshot A*: all modes respect no-fly cells and heading-specific critical risk.

    Distance-normalized nonnegative cost; Euclidean heuristic is admissible.
    The 'risk' mode is distance + risk; it does not claim globally minimum average risk.
    """
    if mode not in ("shortest", "risk", "balanced", "weather", "robust"):
        raise ValueError("未知规划模式")
    if not 0 < critical <= 1 or min(risk_weight, energy_weight, time_weight, uncertainty_weight) < 0:
        raise ValueError("规划阈值或权重无效")
    if uncertainty_measure not in ("std", "probability"):
        raise ValueError("不确定性项仅支持 std / probability")
    if mode == "robust" and grid.residual_model is None:
        raise ValueError("鲁棒规划需要显式提供残差分布")
    evaluator = evaluator or RiskEvaluator(grid, profile, weights, critical)
    start, goal = tuple(start), tuple(goal)
    for node in (start, goal):
        if not grid.contains(node) or node in grid.blocked:
            raise NoRouteError("起终点超出网格或位于禁飞区")
    if start == goal:
        route = summarize(grid, [start], profile, weights, mode, evaluator)
        if route.max_risk >= critical or (enforce_physical_limits and evaluator.surface(0)["physical_exceedance"][start]):
            raise NoRouteError("起点风险超过阈值")
        return route
    queue = [(0., 0., start)]
    costs, parents = {start: 0.}, {}
    while queue:
        _, cost, current = heapq.heappop(queue)
        if cost > costs[current]:
            continue
        if current == goal:
            nodes = [goal]
            while nodes[-1] != start:
                nodes.append(parents[nodes[-1]])
            return summarize(grid, nodes[::-1], profile, weights, mode, evaluator)
        for dr, dc in [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]:
            neighbor = (current[0] + dr, current[1] + dc)
            if not grid.contains(neighbor) or neighbor in grid.blocked:
                continue
            # Prevent diagonal corner cutting through no-fly or critical cells.
            heading = bearing(current, neighbor)
            sides = [(current[0] + dr, current[1]), (current[0], current[1] + dc)] if dr and dc else []
            surface = evaluator.surface(heading)
            point_surface = surface["point"]
            if enforce_physical_limits and any(surface["physical_exceedance"][p] for p in [current, neighbor, *sides]):
                continue
            if any(p in grid.blocked or point_surface[p] >= critical for p in sides):
                continue
            distance, risk, maximum, seconds, energy = edge_metrics(grid, current, neighbor, profile, weights, evaluator)
            if maximum >= critical:
                continue
            edge_cost = distance / grid.cell_size_m
            if mode == "robust":
                surface = evaluator.surface(heading)
                expected = (surface["mean"][current] + surface["mean"][neighbor]) / 2
                uncertainty = (surface[uncertainty_measure][current] + surface[uncertainty_measure][neighbor]) / 2
                edge_cost += (risk_weight * expected + uncertainty_weight * uncertainty) * distance / grid.cell_size_m
            elif mode != "shortest":
                edge_cost += risk_weight * risk * distance / grid.cell_size_m
            if mode in ("balanced", "weather", "robust"):
                edge_cost += energy_weight * energy / (profile["power_w"] * grid.cell_size_m / profile["cruise_speed_mps"] / 3600)
                if mode == "balanced":
                    edge_cost += time_weight * seconds / (grid.cell_size_m / profile["cruise_speed_mps"])
            candidate = cost + edge_cost
            if candidate < costs.get(neighbor, math.inf):
                costs[neighbor], parents[neighbor] = candidate, current
                heuristic = math.dist(neighbor, goal)
                heapq.heappush(queue, (candidate + heuristic, candidate, neighbor))
    raise NoRouteError("在禁飞区、风险阈值及所启用的机型约束下未找到可行航线")
