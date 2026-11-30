"""Orchestrate legacy baselines and scenario-budget policies over shared weather sources."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd

from src.data.demo import demo_grid
from src.data.real_dataset import load_validation_config
from src.data.replay import replay_time, window_semantics
from src.data.live_weather import regional_forecast, forecast_time
from src.evaluation.real_backtest import snapshot_to_grid
from src.models.uncertainty import ResidualDistribution
from src.models.weather_corrector import WeatherCorrector
from src.models.replay_service import hybrid_replay_artifacts, hybrid_replay_forecast
from src.planner.baselines import compare_routes
from src.planner.dynamic_planner import replan
from src.planner.grid import WeatherGrid
from src.planner.mission_optimizer import optimize_candidates
from src.risk.explainability import compare_explanations, explain_route
from src.risk.probabilistic import RiskEvaluator
from src.risk.decision import assess_route_decision
from src.utils.config import load_config
from api.adapters.spatial_weather import localized_forecast, spatial_metadata


ROOT = Path(__file__).resolve().parents[2]
MODES = {
    "DEMO_SYNTHETIC": {
        "label": "SYNTHETIC DEMO",
        "description": "Deterministic engineering demonstration; not observed weather.",
        "planning_role": "synthetic forecast-side weather",
    },
    "REAL_HISTORICAL": {
        "label": "REAL HISTORICAL",
        "description": "Locked historical decision replay using forecast-side data only.",
        "planning_role": "real fixed-lead historical forecast",
    },
    "LIVE_FORECAST": {
        "label": "LIVE FORECAST",
        "description": "Current Open-Meteo forecast; availability depends on the upstream API.",
        "planning_role": "live forecast",
    },
}


@lru_cache(maxsize=1)
def configs():
    return load_config(), load_config("uav_profiles.yaml"), load_validation_config(ROOT / "config/validation_mvp.yaml")


@lru_cache(maxsize=1)
def real_test_data():
    columns = ["time", "information_time", "point_id", "latitude", "longitude", "height_m", "source",
               "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature", "humidity",
               "pair_usable_full_risk", "split"]
    frame = pd.read_parquet(ROOT / "data/processed/paired/real_weather_pairs.parquet", columns=columns,
                            filters=[("split", "=", "test")])
    frames=[frame]
    for name in ('winter','summer'):
        path=ROOT/f'outputs/validation/{name}_pairs.parquet'
        if path.exists():frames.append(pd.read_parquet(path,columns=columns))
    spring=ROOT/'outputs/rain/spring_pairs.parquet'
    if spring.exists():frames.append(pd.read_parquet(spring,columns=columns))
    frame=pd.concat(frames,ignore_index=True).drop_duplicates(['time','point_id','height_m']).sort_values(['time','point_id','height_m'])
    frame["time"] = pd.to_datetime(frame.time, utc=True)
    frame["information_time"] = pd.to_datetime(frame.information_time, utc=True)
    return frame


@lru_cache(maxsize=1)
def historical_timeline():
    frame = real_test_data()
    first = frame.time.min()
    counts = frame.groupby("time").size()
    times = counts[counts == 36].index.sort_values()
    examples=[{"hour": 0, "label": "11/07 14:00 · 原始回放"},{"hour": 30, "label": "11/08 20:00 · 侧风变化"}]
    for stamp,label in [('2026-01-01','2026 冬季独立时段'),('2026-07-01','2026 夏季独立时段')]:
        time=pd.Timestamp(stamp,tz='UTC')
        if time in times:examples.append({'hour':int((time-first).total_seconds()/3600),'label':label})
    return {"mode": "REAL_HISTORICAL", "timezone": "Asia/Shanghai", "step_hours": 1,
            "source": "Open-Meteo Previous Runs", "refresh_interval_seconds": None,
            "examples": examples,
            "frames": [{"hour": int((time - first).total_seconds() / 3600), "valid_time": time.isoformat()}
                       for time in times]}


def weather_timeline(mode):
    if mode == "REAL_HISTORICAL":
        return historical_timeline()
    first = forecast_time(0)
    return {"mode": mode, "timezone": "Asia/Shanghai", "step_hours": 1,
            "source": "Open-Meteo regional forecast", "refresh_interval_seconds": 300,
            "frames": [{"hour": hour, "valid_time": (first + pd.Timedelta(hours=hour)).isoformat()}
                       for hour in range(48)]}


@lru_cache(maxsize=1)
def real_artifacts():
    model = WeatherCorrector.load(ROOT / "outputs/real/models/models/weather_corrector_selected.joblib")
    manifest = json.loads((ROOT / "outputs/real/models/manifest.json").read_text(encoding="utf-8"))
    residuals = {int(height): ResidualDistribution.load(ROOT / "outputs/real/models" / name)
                 for height, name in manifest["uncertainty"]["altitude_banks"].items()}
    return model, residuals, manifest


def _real_grid(altitude: int, hour: int, optimized=False):
    _, _, validation = configs()
    data = hybrid_replay_forecast() if optimized else real_test_data()
    valid_time = replay_time(data, hour)
    snapshot = data[(data.time == valid_time) & (data.height_m == altitude)]
    model, residuals, _ = hybrid_replay_artifacts() if optimized else real_artifacts()
    corrected = snapshot if optimized else model.predict(snapshot)
    residuals[altitude].assert_available(corrected.information_time.iloc[0], model.kind)
    grid = snapshot_to_grid(corrected, validation, reference=False, residual=residuals[altitude])
    grid.valid_time = pd.Timestamp(valid_time)
    grid.information_time = pd.Timestamp(corrected.information_time.iloc[0])
    grid.optimized = optimized
    return grid


def _live_grid(altitude: int, hour: int, refresh=False):
    _, residuals, _ = real_artifacts()
    _, _, validation = configs()
    return regional_forecast.grid(validation, altitude, hour, residuals[altitude], force=refresh)


def build_grid(mode: str, altitude: int, hour: int, storm: bool = False, optimized=False, refresh=False,
               spatial_weather=False):
    app_config, _, _ = configs()
    if mode == "REAL_HISTORICAL":
        grid = _real_grid(altitude, hour, optimized)
    elif mode == "LIVE_FORECAST":
        grid = _live_grid(altitude, hour, refresh)
        grid.optimized = optimized
    else:
        return demo_grid(app_config["demo"], altitude, hour, storm)
    return localized_forecast(grid, altitude) if spatial_weather else grid


def default_nodes(mode: str):
    return ((2, 2), (18, 18)) if mode != "DEMO_SYNTHETIC" else ((2, 2), (22, 22))


def _iso(value):
    return value.isoformat() if value is not None else None


def grid_metadata(grid, mode: str, altitude: int):
    _, _, validation = configs()
    if mode == "REAL_HISTORICAL":
        _, _, model_manifest = real_artifacts()
        return {
            **spatial_metadata(grid),
            "data_mode": mode,
            "mode_label": MODES[mode]["label"],
            "forecast_source": "Open-Meteo Previous Runs best_match",
            "forecast_valid_time": _iso(getattr(grid, "valid_time", None)),
            "forecast_information_time": _iso(getattr(grid, "information_time", None)),
            "forecast_issue_time_status": "unavailable_by_provider",
            "lead_time_hours": 24,
            "model_version": "validation_gated_hybrid_v1" if getattr(grid, "optimized", False) else f"real_models_v1/{model_manifest['selected_model']}",
            "dataset_version": "hangzhou_external_2026_v2" if getattr(grid,'valid_time',pd.Timestamp('2025-01-01',tz='UTC')).year==2026 else "real_hangzhou_mvp_v1",
            "risk_model_version": "continuous_risk_v0.2",
            "residual_calibration_version": "hybrid_empirical_bootstrap_by_altitude_v1" if getattr(grid, "optimized", False) else model_manifest["uncertainty"]["version"],
            "enforce_physical_limits": getattr(grid, "optimized", False),
            "altitude_m": altitude,
            "mission_label": validation["mission"]["label"],
            "decision_constraint": "fixed departure-time weather snapshot",
        }
    return {
        **spatial_metadata(grid),
        "data_mode": mode,
        "mode_label": MODES[mode]["label"],
        "forecast_source": grid.source,
        "forecast_valid_time": _iso(getattr(grid, "valid_time", None)),
        "forecast_information_time": _iso(getattr(grid, "information_time", None)),
        "forecast_issue_time_status": "synthetic" if mode == "DEMO_SYNTHETIC" else "unavailable_by_provider",
        "lead_time_hours": None,
        "model_version": "synthetic_demo_v1" if mode == "DEMO_SYNTHETIC" else "live_raw_v1",
        "dataset_version": "synthetic_demo_v1" if mode == "DEMO_SYNTHETIC" else "live_ephemeral",
        "risk_model_version": "continuous_risk_v0.2",
        "residual_calibration_version": "synthetic_demo_residuals" if mode == "DEMO_SYNTHETIC" else "real_validation_residuals_v1",
        "altitude_m": altitude,
        "mission_label": "simulated mission endpoints",
        "decision_constraint": "fixed departure-time weather snapshot",
        "sample_point_count": getattr(grid, "sample_point_count", None),
        "provider_grid_point_count": getattr(grid, "provider_grid_point_count", None),
        "retrieved_at": _iso(getattr(grid, "information_time", None)),
        "refresh_interval_seconds": getattr(grid, "refresh_interval_seconds", None),
        "forecast_status": getattr(grid, "forecast_status", None),
        "forecast_age_seconds": getattr(grid, "forecast_age_seconds", None),
        "enforce_physical_limits": getattr(grid, "optimized", False),
    }


def mission_metadata(grid, request, profile, budget_engine=None):
    """Keep original plans and forecast-update exports under one provenance contract."""
    metadata = grid_metadata(grid, request.mode, request.altitude_m)
    metadata.update(
        planning_policy='scenario_budget' if request.budget_enabled else 'weighted',
        risk_budget=request.risk_budget if request.budget_enabled else None,
        decision_constraint='arrival-time forecast with whole-route scenario budget'
        if request.budget_enabled and request.time_aware else 'fixed departure-time weather snapshot',
        scenario_model=request.scenario_model,
        observation=budget_engine.observation if budget_engine else None,
        precipitation_model=request.precipitation_model,
        scenario_calibration=budget_engine.calibration if budget_engine else None,
        decision_time=_iso(getattr(budget_engine, 'decision_time', None)
                           if budget_engine else request.decision_time or getattr(grid, 'valid_time', None)),
        uav_profile=request.uav_profile, profile_name=profile['name'],
        profile_source=profile.get('manufacturer_source'),
        usable_energy_wh=profile.get('usable_energy_wh'),
        mission_duration_limit_s=profile.get('mission_duration_limit_s'))
    return metadata


def route_decision(grid, route, profile, mode):
    decision = assess_route_decision(grid, route, profile, mode)
    if route.mode == 'budget':
        decision.update(physical_thresholds_passed=route.feasible, violations=[],
                        status='DEMO_ONLY' if mode == 'DEMO_SYNTHETIC' else 'REVIEW_REQUIRED',
                        reasons=['沿预计到达时刻检查整程风险预算与机型约束'])
    return decision


def route_payload(route, grid, altitude: int, route_id: str):
    coordinates = []
    for index,node in enumerate(route.nodes):
        lat, lon = grid.latlon(node)
        coordinates.append({"latitude": lat, "longitude": lon, "altitude_m": altitude,
                            "row": float(node[0]), "col": float(node[1]),
                            **({"arrival_s":route.arrival_seconds[index]} if hasattr(route,'arrival_seconds') else {})})
    node_json = json.dumps(route.nodes, separators=(",", ":"), sort_keys=False)
    return {
        "route_id": route_id,
        "method": route.mode,
        "nodes": [list(node) for node in route.nodes],
        "coordinates": coordinates,
        "path_hash": hashlib.sha256(node_json.encode()).hexdigest(),
        "distance_m": route.distance_m,
        "duration_s": route.duration_s,
        "energy_wh": route.energy_wh,
        "point_risk": route.risk,
        "max_risk": route.max_risk,
        "expected_risk": route.expected_risk,
        "risk_std": route.risk_std,
        "risk_interval": route.risk_interval,
        "risk_score_exceedance_frequency": route.high_risk_probability,
        "uncertainty_exposure": route.uncertainty_exposure,
        "feasible": route.feasible,
        "failure_reason": route.reason,
        "budget_report": getattr(route,"budget_report",None),
    }


def risk_field_payload(grid, profile, weights, critical: float, heading: float = 45.0):
    surface = RiskEvaluator(grid, profile, weights, critical).surface(heading)
    cells = []
    for row, col in np.ndindex(grid.shape):
        lat, lon = grid.latlon((row, col))
        weather = grid.weather((row, col))
        cells.append({"row": row, "col": col, "latitude": lat, "longitude": lon,
                      "risk": float(surface["mean"][row, col]), "point_risk": float(surface["point"][row, col]),
                      "uncertainty": float(surface["std"][row, col]),
                      "exceedance_frequency": float(surface["probability"][row, col]),
                      "wind_speed": weather["wind_speed"], "wind_direction": weather["wind_direction"],
                      "gust": weather["gust"], "rain": weather["rain"], "visibility": weather["visibility"],
                      "blocked": (row, col) in grid.blocked})
    return {"rows": grid.shape[0], "cols": grid.shape[1], "cell_size_m": grid.cell_size_m,
            "heading_deg": heading, "cells": cells, "risk_basis": "snapshot_residuals",
            "risk_samples": 64 if grid.residual_model is not None else 1,
            "risk_score_threshold": critical, "evaluation_time": _iso(getattr(grid, 'valid_time', None))}


def weather_field_payload(grid):
    cells = []
    for row, col in np.ndindex(grid.shape):
        lat, lon = grid.latlon((row, col))
        cells.append({"row": row, "col": col, "latitude": lat, "longitude": lon, **grid.weather((row, col))})
    return {"rows": grid.shape[0], "cols": grid.shape[1], "cell_size_m": grid.cell_size_m, "cells": cells}


def plan_mission(request) -> dict[str, Any]:
    app_config, profiles, _ = configs()
    grid = build_grid(request.mode, request.altitude_m, request.hour, optimized=request.optimized,
                      refresh=request.refresh_weather, spatial_weather=request.spatial_weather)
    if request.decision_time is not None:
        cutoff = pd.Timestamp(request.decision_time)
        if cutoff > grid.valid_time:
            raise ValueError('决策时刻不能晚于候选起飞时刻')
        if grid.information_time > cutoff:
            raise ValueError('候选预报在所选决策时刻尚不可用')
    start_default, goal_default = default_nodes(request.mode)
    start = (request.start.row, request.start.col) if request.start else start_default
    goal = (request.goal.row, request.goal.col) if request.goal else goal_default
    profile = profiles[request.uav_profile]
    budget_engine=None
    if request.budget_enabled:
        from api.adapters.budget_service import weather_engine
        budget_engine=weather_engine(request,grid,profile,app_config['risk']['weights'])
        grid=budget_engine.initial
    routes, failures = compare_routes(
        grid, start, goal, profile, app_config["risk"]["weights"], critical=app_config["risk"]["critical"],
        risk_weight=request.risk_weight, uncertainty_weight=request.uncertainty_weight,
        energy_weight=app_config["planner"]["energy_weight"], time_weight=app_config["planner"]["time_weight"],
        enforce_physical_limits=request.optimized and request.mode in {"REAL_HISTORICAL", "LIVE_FORECAST"})
    if request.budget_enabled:
        from api.adapters.budget_service import add_budget_route
        add_budget_route(request,grid,profile,app_config['risk']['weights'],routes,failures,start,goal,budget_engine)
    mission_id = uuid4().hex
    route_payloads = {}
    for name, route in routes.items():
        rid = f"{mission_id}:{name}"
        route_payloads[name] = route_payload(route, grid, request.altitude_m, rid)
        route_payloads[name]["decision"] = route_decision(grid, route, profile, request.mode)
        ROUTES[rid] = (mission_id, name)
    result = {
        "mission_id": mission_id,
        "metadata": mission_metadata(grid, request, profile, budget_engine),
        "request": request.model_dump(mode="json"),
        "start": list(start), "goal": list(goal),
        "routes": route_payloads, "failures": failures,
        "route_divergence": {
            "shortest_vs_weather_pct": divergence(routes.get("shortest"), routes.get("weather")),
            "shortest_vs_robust_pct": divergence(routes.get("shortest"), routes.get("robust")),
        },
    }
    MISSIONS[mission_id] = {"request": request, "grid": grid, "profile": profile, "routes": routes, "result": result}
    return result


def divergence(a, b):
    if a is None or b is None:
        return None
    aa, bb = set(a.nodes), set(b.nodes)
    union = len(aa | bb)
    return 0.0 if not union else 100.0 * (1.0 - len(aa & bb) / union)


def explain(mission_id: str, route_method: str):
    mission = MISSIONS[mission_id]
    snapshot = mission.get("replan_snapshots", {}).get(route_method)
    route = snapshot["route"] if snapshot else mission["replanned"] if route_method == "replanned" else mission["routes"][route_method]
    grid = snapshot["grid"] if snapshot else mission["event_grid"] if route_method == "replanned" else mission["grid"]
    if hasattr(route,'temporal_explanation'):
        return {'mission_id':mission_id,'route_method':route_method,'comparison_to_shortest':None,
                'interpretation':'arrival-time weather contribution decomposition',**route.temporal_explanation}
    app_config, _, _ = configs()
    result = explain_route(grid, route, mission["profile"], app_config["risk"]["weights"],
                           app_config["risk"]["critical"])
    evaluator = RiskEvaluator(grid, mission["profile"], app_config["risk"]["weights"],
                              app_config["risk"]["critical"])
    for item in result["segments"]:
        lat, lon = grid.latlon(item["start"])
        item["location"] = {"latitude": lat, "longitude": lon}
        weather = grid.weather(item["start"])
        item.update(wind_speed_mps=weather["wind_speed"], wind_direction_deg=weather["wind_direction"],
                    rain_mm_h=weather["rain"], visibility_m=weather["visibility"],
                    uncertainty=evaluator.node(item["start"], item["heading_deg"])["std"])
    comparison = None
    shortest = mission["routes"].get("shortest")
    if route_method not in ("shortest", "replanned") and snapshot is None and shortest is not None:
        before = explain_route(grid, shortest, mission["profile"], app_config["risk"]["weights"],
                               app_config["risk"]["critical"])
        comparison = compare_explanations(before, result)
        comparison.update(
            route_changed=shortest.nodes != route.nodes,
            distance_increase_pct=(route.distance_m / shortest.distance_m - 1) * 100 if shortest.distance_m else 0,
            display_message=("No route change under current historical field."
                             if shortest.nodes == route.nodes else comparison["narrative"]),
        )
    return {"mission_id": mission_id, "route_method": route_method,
            "interpretation": "contribution decomposition; not causal attribution and not SHAP",
            "comparison_to_shortest": comparison, **result}


def replan_mission(mission_id: str, method: str, current_fraction: float):
    mission = MISSIONS[mission_id]
    request = mission["request"]
    if request.mode != "DEMO_SYNTHETIC":
        raise ValueError("Dynamic weather-event replanning is available only in DEMO_SYNTHETIC mode")
    original = mission["routes"][method]
    if len(original.nodes) < 2:
        raise ValueError("A stationary mission has no remaining route to replan")
    event_grid = build_grid(request.mode, request.altitude_m, request.hour, storm=True)
    # The client playback clock is distance-weighted, so use the same progress convention.
    import math
    import bisect
    cumulative = [0.]
    for a, b in zip(original.nodes, original.nodes[1:]):
        cumulative.append(cumulative[-1] + math.dist(a, b))
    index = min(len(original.nodes) - 2, max(0, bisect.bisect_right(cumulative, cumulative[-1] * current_fraction) - 1))
    app_config, _, _ = configs()
    updated, triggered = replan(
        event_grid, original, index, mission["profile"], app_config["risk"]["weights"],
        threshold=app_config["planner"]["replan_threshold"],
        probability_threshold=app_config["planner"]["replan_probability"],
        critical=app_config["risk"]["critical"], risk_weight=request.risk_weight,
        uncertainty_weight=request.uncertainty_weight, energy_weight=app_config["planner"]["energy_weight"],
        time_weight=app_config["planner"]["time_weight"])
    rid = f"{mission_id}:replanned:{uuid4().hex[:8]}"
    payload = route_payload(updated, event_grid, request.altitude_m, rid)
    payload["decision"] = assess_route_decision(event_grid, updated, mission["profile"], request.mode)
    ROUTES[rid] = (mission_id, rid)
    mission.setdefault("replan_snapshots", {})[rid] = {"route": updated, "grid": event_grid, "payload": payload}
    # Keep the latest eight event snapshots per task; older route IDs expire explicitly.
    while len(mission["replan_snapshots"]) > 8:
        oldest = next(iter(mission["replan_snapshots"]))
        del mission["replan_snapshots"][oldest]
        ROUTES.pop(oldest, None)
    mission["event_grid"] = event_grid
    mission["replanned"] = updated
    return {"mission_id": mission_id, "triggered": triggered, "current_index": index,
            "event_label": "SYNTHETIC WEATHER EVENT", "route": payload,
            "risk_field": risk_field_payload(event_grid, mission["profile"], app_config["risk"]["weights"], app_config["risk"]["critical"]),
            "notice": "Synthetic engineering demonstration; no real-world operational claim."}


def flight_window(mode: str, altitude: int, start_hour: int, profile_name: str, optimized=True):
    app_config, profiles, _ = configs()
    points = []
    for hour in range(start_hour, min(start_hour + 6, 48)):
        grid = build_grid(mode, altitude, hour, optimized=optimized)
        start, goal = default_nodes(mode)
        routes, failures = compare_routes(grid, start, goal, profiles[profile_name], app_config["risk"]["weights"],
                                          critical=app_config["risk"]["critical"],
                                          risk_weight=app_config["planner"]["risk_weight"],
                                          uncertainty_weight=app_config["planner"]["uncertainty_weight"],
                                          energy_weight=app_config["planner"]["energy_weight"],
                                          enforce_physical_limits=optimized and mode == "REAL_HISTORICAL")
        robust = routes.get("robust")
        points.append({"hour": hour, "valid_time": _iso(getattr(grid, "valid_time", None)),
                       "expected_risk": robust.expected_risk if robust else None,
                       "uncertainty": robust.risk_std if robust else None,
                       "feasible": robust is not None, "failure": failures.get("robust")})
    return {"mode": mode, "altitude_m": altitude, "points": points, **window_semantics(mode)}


def optimize_mission(request):
    if request.budget_enabled:
        from api.adapters.budget_service import optimize_budget_options
        return optimize_budget_options(request)
    start = (request.start.row, request.start.col) if request.start else (2, 2)
    goal = (request.goal.row, request.goal.col) if request.goal else (18, 18)
    return _optimize_cached(request.start_hour, request.horizon_hours, start, goal, request.uav_profile,
                            request.delay_penalty, request.uncertainty_weight, tuple(sorted(set(request.altitudes_m))),
                            request.spatial_weather, request.route_risk_weight, request.route_uncertainty_weight)


@lru_cache(maxsize=64)
def _optimize_cached(start_hour, horizon, start, goal, profile_name, delay_penalty, uncertainty_weight, altitudes,
                     spatial_weather=False, route_risk_weight=6., route_uncertainty_weight=4.):
    config, profiles, _ = configs()
    def factory(altitude, hour):
        return build_grid("REAL_HISTORICAL", altitude, hour, optimized=True, spatial_weather=spatial_weather)
    first = factory(altitudes[0], start_hour)
    result = optimize_candidates(factory,
        start, goal, profiles[profile_name], config["risk"]["weights"], first.valid_time,
        [frame["hour"] for frame in historical_timeline()["frames"]
         if start_hour <= frame["hour"] < start_hour + horizon], altitudes=altitudes,
        delay_penalty=delay_penalty, uncertainty_weight=uncertainty_weight,
        route_risk_weight=route_risk_weight, route_uncertainty_weight=route_uncertainty_weight,
        energy_weight=config['planner']['energy_weight'], critical=config['risk']['critical'])
    result["spatial_weather"] = spatial_weather
    return result


from api.state import MissionRepository
_repository = MissionRepository()
MISSIONS = _repository
ROUTES = _repository.routes
