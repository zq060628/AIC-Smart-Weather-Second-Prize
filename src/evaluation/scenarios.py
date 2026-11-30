"""Synthetic benchmark generator. Forecast and reference are distinct fields."""
import numpy as np
from src.data.demo import demo_grid
from src.planner.grid import WeatherGrid

EVENTS = ["normal", "wind", "gust", "rain", "visibility", "compound"]


def synthetic_case(config, height, day, seed=2026):
    grid = demo_grid(config, height, hour=(day * 3) % 24)
    event = EVENTS[day % len(EVENTS)]
    n = grid.shape[0]
    r, c = np.indices(grid.shape)
    blob = np.exp(-((r - n * .55) ** 2 + (c - n * .45) ** 2) / (2 * (n * .2) ** 2))
    if event == "normal":
        grid.fields["wind_speed"] *= .4
        grid.fields["gust"] *= .4
        grid.fields["rain"] *= .1
        grid.fields["visibility"] += 8000
    if event in ("wind", "compound"):
        grid.fields["wind_speed"] += 7 * blob
    if event in ("gust", "compound"):
        grid.fields["gust"] += 12 * blob
    if event in ("rain", "compound"):
        grid.fields["rain"] += 7 * blob
    if event in ("visibility", "compound"):
        grid.fields["visibility"] = np.maximum(200, grid.fields["visibility"] - 6000 * blob)
    grid.source = "synthetic-forecast"
    # Independent RNG stream for the withheld realization, not the MC draws.
    rng = np.random.default_rng(seed + day * 1000 + height)
    shared = rng.normal()
    reference_fields = {k: value.copy() for k, value in grid.fields.items()}
    for variable, scale in [("wind_speed", 1.7), ("gust", 2.3), ("rain", .65), ("visibility", 1400)]:
        error = (.65 * shared + .35 * rng.normal(size=grid.shape)) * scale * grid.uncertainty_scale
        reference_fields[variable] = np.maximum(0, reference_fields[variable] + error)
    reference = WeatherGrid(reference_fields, grid.cell_size_m, grid.latitude, grid.longitude,
                            set(grid.blocked), source="synthetic-reference")
    return grid, reference, event
