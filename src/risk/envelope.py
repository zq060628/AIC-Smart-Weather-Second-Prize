"""Declared prototype operating envelope, independent of weighted risk scores."""
import numpy as np


def physical_exceedance(weather, heading, profile):
    crosswind = np.abs(weather["wind_speed"] * np.sin(np.deg2rad(weather["wind_direction"] - heading)))
    return ((weather["wind_speed"] > profile["wind_safe_mps"])
            | (crosswind > profile["crosswind_safe_mps"])
            | (weather["gust"] > profile["gust_safe_mps"])
            | (weather["rain"] > profile["rain_safe_mm_h"])
            | (weather["visibility"] < profile["visibility_safe_m"]))
