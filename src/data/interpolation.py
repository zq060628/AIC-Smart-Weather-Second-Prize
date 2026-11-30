import numpy as np


def interpolate_wind(speed_low, direction_low, speed_high, direction_high, fraction):
    """Linear interpolation of wind vectors, including wraparound at north."""
    if not 0 <= fraction <= 1:
        raise ValueError("高度插值比例必须在 [0,1]")
    a, b = np.deg2rad(direction_low), np.deg2rad(direction_high)
    u = (1 - fraction) * speed_low * np.sin(a) + fraction * speed_high * np.sin(b)
    v = (1 - fraction) * speed_low * np.cos(a) + fraction * speed_high * np.cos(b)
    return np.hypot(u, v), np.rad2deg(np.arctan2(u, v)) % 360
