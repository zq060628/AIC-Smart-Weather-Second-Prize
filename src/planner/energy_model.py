def estimate_segment(distance_m, headwind_mps, profile):
    """Uncalibrated constant-power proxy, not battery/endurance prediction."""
    speed = max(1.0, profile["cruise_speed_mps"] - headwind_mps)
    seconds = distance_m / speed
    energy_wh = profile["power_w"] * seconds / 3600
    return seconds, energy_wh
