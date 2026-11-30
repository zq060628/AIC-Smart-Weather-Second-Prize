import math


def bearing(a, b):
    """Local grid heading: rows point north, columns point east; degrees clockwise."""
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360


def grid_to_latlon(row, col, latitude, longitude, cell_size_m):
    return (latitude + row * cell_size_m / 111320,
            longitude + col * cell_size_m / (111320 * math.cos(math.radians(latitude))))
