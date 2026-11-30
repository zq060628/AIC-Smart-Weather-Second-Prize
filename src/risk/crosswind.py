import math


def wind_components(speed, wind_from_deg, heading_deg):
    """Meteorological wind FROM direction; positive headwind opposes flight."""
    angle = math.radians(wind_from_deg - heading_deg)
    return abs(speed * math.sin(angle)), speed * math.cos(angle)
