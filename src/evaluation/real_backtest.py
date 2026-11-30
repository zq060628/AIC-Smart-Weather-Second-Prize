import hashlib
import json

import numpy as np
import pandas as pd

from src.evaluation.backtest import backtest_case
from src.planner.baselines import compare_routes
from src.planner.grid import WeatherGrid


FIELDS = ["wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature", "humidity"]


def _resize(array, rows, cols):
    old_rows, old_cols = array.shape
    x_old, y_old = np.arange(old_cols), np.arange(old_rows)
    x_new, y_new = np.linspace(0, old_cols - 1, cols), np.linspace(0, old_rows - 1, rows)
    horizontal = np.vstack([np.interp(x_new, x_old, row) for row in array])
    return np.vstack([np.interp(y_new, y_old, horizontal[:, c]) for c in range(cols)]).T


def snapshot_to_grid(snapshot, config, reference=False, residual=None):
    shape = tuple(config["region"]["weather_sampling_shape"])
    route_grid = config["region"]["route_grid"]
    if snapshot.point_id.nunique() != shape[0] * shape[1] or snapshot.duplicated("point_id").any():
        raise ValueError("Weather snapshot does not contain one row per configured sample point")
    ordered = snapshot.assign(
        sample_row=snapshot.point_id.str.extract(r"p(\d+)_")[0].astype(int),
        sample_col=snapshot.point_id.str.extract(r"_(\d+)$")[0].astype(int),
    ).sort_values(["sample_row", "sample_col"])
    suffix = "_reference" if reference else ""
    fields = {}
    speed = ordered[f"wind_speed{suffix}"].to_numpy().reshape(shape)
    direction = ordered[f"wind_direction{suffix}"].to_numpy().reshape(shape)
    angle = np.deg2rad(direction)
    u = _resize(speed * np.sin(angle), route_grid["rows"], route_grid["cols"])
    v = _resize(speed * np.cos(angle), route_grid["rows"], route_grid["cols"])
    fields["wind_speed"] = np.hypot(u, v)
    fields["wind_direction"] = np.rad2deg(np.arctan2(u, v)) % 360
    for variable in ["gust", "rain", "visibility", "temperature", "humidity"]:
        raw = ordered[f"{variable}{suffix}"].to_numpy(dtype=float).reshape(shape)
        fields[variable] = _resize(raw, route_grid["rows"], route_grid["cols"])
    bbox = config["region"]["geographic_bbox"]
    source = (str(ordered.source_reference.iloc[0]) if reference
              else str(ordered.source.iloc[0]) + "+weather-correction")
    return WeatherGrid(fields, route_grid["cell_size_m"], bbox["south"], bbox["west"],
                       source=source, residual_model=None if reference else residual)


def planned_path_hash(forecast_grid, start, goal, profile, weights, critical, planner):
    routes, _ = compare_routes(forecast_grid, start, goal, profile, weights, critical, **planner)
    return hash_routes(routes)


def hash_routes(routes):
    payload = {name: route.nodes for name, route in sorted(routes.items())}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def run_scene(snapshot, config, profile, residual):
    forecast_grid = snapshot_to_grid(snapshot, config, reference=False, residual=residual)
    reference_grid = snapshot_to_grid(snapshot, config, reference=True)
    start = tuple(config["mission"]["start_point"]["grid"])
    goal = tuple(config["mission"]["end_point"]["grid"])
    planner = {
        "risk_weight": config["planner"]["risk_weight"],
        "uncertainty_weight": config["planner"]["uncertainty_weight"],
        "energy_weight": config["planner"]["energy_weight"],
        "time_weight": config["planner"]["time_weight"],
    }
    rows, routes = backtest_case(
        forecast_grid, reference_grid, start, goal, profile, config["risk"]["weights"],
        critical=config["risk"]["critical"], unsafe_threshold=config["risk"]["threshold"], **planner)
    return rows, routes, hash_routes(routes), forecast_grid, reference_grid


def run_localized_scene(snapshot, config, profile, residual, localizer):
    """Plan on localized forecast only; localize reference only for frozen-route evaluation."""
    height = int(snapshot.height_m.iloc[0])
    forecast_background = snapshot_to_grid(snapshot, config, reference=False, residual=residual)
    reference_background = snapshot_to_grid(snapshot, config, reference=True)
    forecast_grid = localizer.apply(forecast_background, height, role="forecast")
    reference_grid = localizer.apply(reference_background, height, role="reference")
    start = tuple(config["mission"]["start_point"]["grid"])
    goal = tuple(config["mission"]["end_point"]["grid"])
    planner = {
        "risk_weight": config["planner"]["risk_weight"],
        "uncertainty_weight": config["planner"]["uncertainty_weight"],
        "energy_weight": config["planner"]["energy_weight"],
        "time_weight": config["planner"]["time_weight"],
    }
    rows, routes = backtest_case(
        forecast_grid, reference_grid, start, goal, profile, config["risk"]["weights"],
        critical=config["risk"]["critical"], unsafe_threshold=config["risk"]["threshold"], **planner)
    return rows, routes, hash_routes(routes), forecast_grid, reference_grid
