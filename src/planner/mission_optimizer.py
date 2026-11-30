"""Joint departure/altitude selection at one explicit information cutoff.

Candidates are fixed-altitude snapshot routes, not in-flight altitude changes.
"""
import pandas as pd
from src.planner.astar import astar, NoRouteError
from src.risk.decision import assess_route_decision


def optimize_candidates(grid_factory, start, goal, profile, weights, decision_time, hours,
                        altitudes=(60, 80, 100, 120), delay_penalty=.02,
                        uncertainty_weight=1., data_mode="REAL_HISTORICAL",
                        route_risk_weight=6., route_uncertainty_weight=4., energy_weight=.3,
                        critical=.85):
    cutoff = pd.Timestamp(decision_time)
    rows = []
    first_hour = min(hours)
    for hour in hours:
        for altitude in altitudes:
            row = {"hour": int(hour), "altitude_m": int(altitude), "feasible": False, "score": None}
            try:
                grid = grid_factory(altitude, hour)
                information = pd.Timestamp(grid.information_time)
                valid = pd.Timestamp(grid.valid_time)
                row.update(valid_time=valid.isoformat(), information_time=information.isoformat())
                if information > cutoff or valid < cutoff:
                    row["reason"] = "该候选预报在共同决策时刻尚不可用，或已过起飞时刻"
                    rows.append(row)
                    continue
                if grid.residual_model is not None:
                    grid.residual_model.assert_available(cutoff)
                route = astar(grid, start, goal, profile, weights, mode="robust", critical=critical,
                              risk_weight=route_risk_weight, uncertainty_weight=route_uncertainty_weight,
                              energy_weight=energy_weight, enforce_physical_limits=True)
                decision = assess_route_decision(grid, route, profile, data_mode)
                row.update(feasible=bool(decision["physical_thresholds_passed"]),
                    expected_risk=route.expected_risk, uncertainty=route.uncertainty_exposure,
                    distance_m=route.distance_m, duration_s=route.duration_s, energy_wh=route.energy_wh,
                    reason="满足当前预测和所选机型约束" if decision["physical_thresholds_passed"] else "；".join(decision["reasons"]))
                if row["feasible"]:
                    row["score"] = float(route.expected_risk + uncertainty_weight * route.uncertainty_exposure
                                         + delay_penalty * (hour-first_hour))
            except NoRouteError as exc:
                row["reason"] = str(exc)
            rows.append(row)
    available = [row for row in rows if row["feasible"]]
    best = min(available, key=lambda row: (row["score"], row["hour"], row["energy_wh"], row["altitude_m"])) if available else None
    return {"decision_time": cutoff.isoformat(), "candidates": rows, "best": best,
            "feasible_count": len(available), "candidate_count": len(rows),
            "objective": "expected risk + uncertainty_weight * uncertainty exposure + delay_penalty * delay hours",
            "delay_penalty": delay_penalty, "uncertainty_weight": uncertainty_weight,
            "route_risk_weight": route_risk_weight, "route_uncertainty_weight": route_uncertainty_weight,
            "availability_basis": "fixed +24 h provider information-time proxy; not exact issue time",
            "scope": "joint departure and fixed-altitude selection"}
