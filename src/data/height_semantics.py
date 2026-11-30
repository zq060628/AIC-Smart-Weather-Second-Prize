import numpy as np
import pandas as pd


SUPPORTED_HEIGHTS = (60, 80, 100, 120)


def _wind_vector(speed, direction):
    angle = np.deg2rad(direction.astype(float))
    return speed.astype(float) * np.sin(angle), speed.astype(float) * np.cos(angle)


def _vector_blend(speed_low, direction_low, speed_high, direction_high, fraction):
    u0, v0 = _wind_vector(speed_low, direction_low)
    u1, v1 = _wind_vector(speed_high, direction_high)
    u, v = u0 + fraction * (u1 - u0), v0 + fraction * (v1 - v0)
    return np.hypot(u, v), np.rad2deg(np.arctan2(u, v)) % 360


def expand_supported_heights(source_frame, role):
    """Apply the documented vector-height semantics and preserve lineage.

    ERA5 has 10/100 m wind only. Its 120 m field is an explicit extrapolation,
    retained as reanalysis-derived data rather than labelled as an observation.
    """
    if role not in {"forecast", "reference"}:
        raise ValueError("role must be forecast or reference")
    required = {
        "wind_speed_10m", "wind_direction_10m", "wind_speed_100m", "wind_direction_100m",
        "wind_gusts_10m", "precipitation", "temperature_2m", "relative_humidity_2m",
    }
    missing = required - set(source_frame)
    if missing:
        raise ValueError(f"Missing source-level weather: {sorted(missing)}")
    frame = source_frame.copy()
    wind = {
        10: (frame.wind_speed_10m.astype(float), frame.wind_direction_10m.astype(float)),
        100: (frame.wind_speed_100m.astype(float), frame.wind_direction_100m.astype(float)),
    }
    wind[80] = _vector_blend(*wind[10], *wind[100], (80 - 10) / (100 - 10))
    if role == "forecast" and frame.wind_speed_200m.notna().all() and frame.wind_direction_200m.notna().all():
        native_200 = (frame.wind_speed_200m.astype(float), frame.wind_direction_200m.astype(float))
        wind[120] = _vector_blend(*wind[100], *native_200, (120 - 100) / (200 - 100))
        method_120, source_120 = "vector_linear_interpolation_100_200", "100,200"
    else:
        wind[120] = _vector_blend(*wind[10], *wind[100], (120 - 10) / (100 - 10))
        method_120, source_120 = "vector_linear_extrapolation_10_100", "10,100"
    wind[60] = _vector_blend(*wind[10], *wind[80], (60 - 10) / (80 - 10))
    wind[100] = _vector_blend(*wind[80], *wind[120], (100 - 80) / (120 - 80))
    lineage = {
        60: ("10,80", "vector_linear_interpolation_10_80"),
        80: ("10,100", "vector_linear_interpolation_10_100"),
        100: ("80,120", "vector_linear_interpolation_80_120"),
        120: (source_120, method_120),
    }
    rows = []
    for height in SUPPORTED_HEIGHTS:
        item = frame[[c for c in frame.columns if not c.startswith("wind_speed_")
                      and not c.startswith("wind_direction_")]].copy()
        item["height_m"] = height
        item["wind_speed"] = wind[height][0]
        item["wind_direction"] = wind[height][1]
        item["gust"] = frame.wind_gusts_10m.astype(float)
        item["rain"] = frame.precipitation.astype(float)
        item["visibility"] = pd.to_numeric(frame.visibility, errors="coerce")
        item["temperature"] = frame.temperature_2m.astype(float)
        item["humidity"] = frame.relative_humidity_2m.astype(float)
        item["wind_source_variable"] = "wind_speed/direction"
        item["wind_source_height_m"] = lineage[height][0]
        item["wind_interpolation_method"] = lineage[height][1]
        item["wind_derived_flag"] = True
        item["gust_source_variable"] = "wind_gusts_10m"
        item["gust_source_height_m"] = "10"
        item["gust_interpolation_method"] = "none_carried_from_10m"
        item["gust_derived_flag"] = False
        rows.append(item)
    return pd.concat(rows, ignore_index=True)
