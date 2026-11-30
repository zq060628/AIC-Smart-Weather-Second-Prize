import numpy as np
import pandas as pd
from src.planner.grid import WeatherGrid
from src.models.uncertainty import demo_residuals


def demo_grid(config, height=80, hour=0, storm=False):
    """Deterministic synthetic weather, never represented as observed weather."""
    n = config["grid_size"]
    row, col = np.indices((n, n))
    center = n * (0.56 if storm else 0.5)
    blob = np.exp(-((row - center) ** 2 + (col - n * .5) ** 2) / (2 * (n * .16) ** 2))
    factor = 0.65 + 0.35 * np.cos(hour * np.pi / 6)
    speed = (3 + (13 if storm else 9) * blob * factor) * (height / 80) ** .12
    fields = dict(wind_speed=speed, wind_direction=np.full((n, n), (110 + hour * 12.) % 360),
                  gust=speed + 2 + blob * (8 if storm else 4), rain=blob * 4 * factor,
                  visibility=12000 - blob * 10000 * factor,
                  temperature=np.full((n, n), 23.), humidity=np.full((n, n), 75.))
    blocked = {(r, n // 3) for r in range(n // 2 + 2, n // 2 + 6)}
    uncertain_blob = np.exp(-((row - n * .7) ** 2 + (col - n * .3) ** 2) / (2 * (n * .2) ** 2))
    scale = .4 + 2.6 * uncertain_blob
    if storm:
        # Moving western gust front; update both the mean weather and confidence.
        fields["gust"] = fields["gust"] + 10 * uncertain_blob
        fields["wind_speed"] = fields["wind_speed"] + 5 * uncertain_blob
        scale = scale * 1.6
    return WeatherGrid(fields, config["cell_size_m"], config["latitude"], config["longitude"], blocked,
                       residual_model=demo_residuals(), uncertainty_scale=scale)


def demo_weather(config, hours=96, height=80):
    records = []
    for hour in range(hours):
        grid = demo_grid(config, height, hour)
        records.append(dict(time=pd.Timestamp(config["start_time"]) + pd.Timedelta(hours=hour),
                            latitude=config["latitude"], longitude=config["longitude"], height_m=height,
                            source="synthetic-demo", **grid.weather((grid.shape[0] // 2, grid.shape[1] // 2))))
    return pd.DataFrame(records)
