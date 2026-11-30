import math
import numpy as np
import pandas as pd
from src.planner.astar import summarize, edge_metrics
from src.planner.baselines import compare_routes, intersects_cell, METHODS
from src.risk.crosswind import wind_components
from src.utils.geo import bearing
from src.risk.probabilistic import RiskEvaluator


def evaluate_reference(reference, route, profile, weights, unsafe_threshold=.65):
    """Never optimize nodes here: evaluate the fixed forecast-generated route."""
    measured = summarize(reference, route.nodes, profile, weights, route.mode, critical=unsafe_threshold)
    evaluator = RiskEvaluator(reference, profile, weights, critical=unsafe_threshold)
    unsafe, physical, lengths = [], [], []
    for a, b in zip(route.nodes, route.nodes[1:]):
        metrics = edge_metrics(reference, a, b, profile, weights, evaluator)
        unsafe.append(metrics[2] > unsafe_threshold)
        lengths.append(metrics[0])
        violation = False
        for node in (a, b):
            weather = reference.weather(node)
            cross, _ = wind_components(weather["wind_speed"], weather["wind_direction"], bearing(a, b))
            violation |= (weather["wind_speed"] > profile["wind_safe_mps"] or cross > profile["crosswind_safe_mps"]
                          or weather["gust"] > profile["gust_safe_mps"] or weather["rain"] > profile["rain_safe_mm_h"]
                          or weather["visibility"] < profile["visibility_safe_m"])
        physical.append(violation)
    collision = any(intersects_cell(a, b, cell) for a, b in zip(route.nodes, route.nodes[1:]) for cell in reference.blocked)
    return dict(distance_m=measured.distance_m, duration_s=measured.duration_s, reference_mean_risk=measured.risk,
                reference_max_risk=measured.max_risk, unsafe_segment_fraction=float(np.mean(unsafe)) if unsafe else 0.,
                unsafe_distance_fraction=float(np.average(unsafe, weights=lengths)) if lengths else 0.,
                physical_limit_fraction=float(np.mean(physical)) if physical else 0.,
                reference_collision=collision, energy_wh=measured.energy_wh)


def backtest_case(forecast, reference, start, goal, profile, weights, critical=.85, unsafe_threshold=.65, **kwargs):
    if forecast is reference or forecast.source == reference.source:
        raise ValueError("规划预报与事后参考必须具有不同来源，不能用同一份天气自证")
    if forecast.shape != reference.shape or (forecast.cell_size_m, forecast.latitude, forecast.longitude) != (reference.cell_size_m, reference.latitude, reference.longitude):
        raise ValueError("预报与参考网格必须对齐")
    # This is the only optimizer call; it receives no reference fields.
    routes, failures = compare_routes(forecast, start, goal, profile, weights, critical, **kwargs)
    rows = []
    for method in METHODS:
        route = routes.get(method)
        row = dict(method=method, planned=route is not None, feasible=route.feasible if route else False,
                   failure=route.reason if route else failures[method])
        if route:
            row.update(evaluate_reference(reference, route, profile, weights, unsafe_threshold))
            row.update(forecast_risk=route.risk, expected_risk=route.expected_risk, risk_std=route.risk_std,
                       risk_low=route.risk_interval[0], risk_high=route.risk_interval[1],
                       high_risk_probability=route.high_risk_probability)
            row["reference_interval_covered"] = route.risk_interval[0] <= row["reference_mean_risk"] <= route.risk_interval[1]
        rows.append(row)
    baseline = next((r for r in rows if r["method"] == "shortest" and r["feasible"]), None)
    for row in rows:
        row["risk_reduction_vs_shortest"] = None
        row["distance_increase_vs_shortest"] = None
        if baseline and row["feasible"]:
            if baseline["reference_mean_risk"] > 0:
                row["risk_reduction_vs_shortest"] = 1 - row["reference_mean_risk"] / baseline["reference_mean_risk"]
            if baseline["distance_m"] > 0:
                row["distance_increase_vs_shortest"] = row["distance_m"] / baseline["distance_m"] - 1
    return rows, routes


def aggregate_results(frame):
    rows = []
    for method, group in frame.groupby("method", sort=False):
        valid = group[group.feasible]
        rows.append(dict(method=method, cases=len(group), planned=int(group.planned.sum()), feasible=int(group.feasible.sum()),
                         feasible_fraction=float(group.feasible.mean()),
                         **{column: float(valid[column].mean()) if column in valid and valid[column].notna().any() else None for column in
                            ["distance_m", "duration_s", "reference_mean_risk", "reference_max_risk", "unsafe_segment_fraction",
                             "physical_limit_fraction", "risk_reduction_vs_shortest", "distance_increase_vs_shortest", "reference_interval_covered"]},
                         paired_shortest_cases=int(valid.risk_reduction_vs_shortest.notna().sum())))
    return rows
