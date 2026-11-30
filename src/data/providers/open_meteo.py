from calendar import monthrange
from datetime import date, timedelta

import pandas as pd

from .base import ForecastProvider, ReferenceProvider, WeatherRequest
from .cache import cached_json


SOURCE_VARIABLES = [
    "temperature_2m", "relative_humidity_2m",
    "wind_speed_10m", "wind_direction_10m",
    "wind_speed_100m", "wind_direction_100m",
    "wind_speed_200m", "wind_direction_200m",
    "wind_gusts_10m", "precipitation", "visibility",
]


def _month_chunks(start_date, end_date):
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    cursor = start.replace(day=1)
    while cursor <= end:
        last = cursor.replace(day=monthrange(cursor.year, cursor.month)[1])
        yield max(start, cursor).isoformat(), min(end, last).isoformat()
        cursor = last + timedelta(days=1)


def _responses(payload):
    return payload if isinstance(payload, list) else [payload]


def _parse(payload, points, source, model, suffix=""):
    responses = _responses(payload)
    if len(responses) != len(points):
        raise ValueError(f"Provider returned {len(responses)} locations for {len(points)} requests")
    frames = []
    for response, (point_id, requested_lat, requested_lon) in zip(responses, points):
        if "hourly" not in response:
            raise ValueError(f"Missing hourly weather for {point_id}: {response}")
        hourly = pd.DataFrame(response["hourly"])
        rename = {f"{name}{suffix}": name for name in SOURCE_VARIABLES if f"{name}{suffix}" in hourly}
        hourly = hourly.rename(columns=rename)
        for name in SOURCE_VARIABLES:
            if name not in hourly:
                hourly[name] = pd.NA
        hourly["time"] = pd.to_datetime(hourly["time"], utc=True)
        hourly["point_id"] = point_id
        hourly["requested_latitude"] = requested_lat
        hourly["requested_longitude"] = requested_lon
        hourly["source_grid_latitude"] = response.get("latitude")
        hourly["source_grid_longitude"] = response.get("longitude")
        hourly["source_elevation_m"] = response.get("elevation")
        hourly["source"] = source
        hourly["source_model"] = model
        frames.append(hourly[["time", "point_id", "requested_latitude", "requested_longitude",
                              "source_grid_latitude", "source_grid_longitude", "source_elevation_m",
                              "source", "source_model", *SOURCE_VARIABLES]])
    return pd.concat(frames, ignore_index=True)


class OpenMeteoPreviousRunsProvider(ForecastProvider):
    endpoint = "https://previous-runs-api.open-meteo.com/v1/forecast"
    source = "open-meteo-previous-runs-best-match"
    model = "best_match"

    def fetch(self, request: WeatherRequest):
        if request.lead_time_hours not in range(24, 169, 24):
            raise ValueError("Open-Meteo Previous Runs supports fixed lead time in 24-hour increments")
        day = request.lead_time_hours // 24
        suffix = f"_previous_day{day}"
        variables = [f"{name}{suffix}" for name in SOURCE_VARIABLES]
        chunks = []
        for start, end in _month_chunks(request.start_date, request.end_date):
            params = {
                "latitude": ",".join(str(p[1]) for p in request.points),
                "longitude": ",".join(str(p[2]) for p in request.points),
                "start_date": start, "end_date": end, "timezone": "GMT",
                "wind_speed_unit": "ms", "models": self.model,
                "hourly": ",".join(variables),
            }
            payload, _, _ = cached_json(self.endpoint, params, request.cache_dir, f"forecast_{start}_{end}")
            chunks.append(_parse(payload, request.points, self.source, self.model, suffix))
        frame = pd.concat(chunks, ignore_index=True)
        frame["forecast_lead_time_hours"] = request.lead_time_hours
        frame["forecast_initialization_time"] = pd.NaT
        frame["forecast_initialization_status"] = "unavailable_by_provider"
        frame["information_time"] = frame.time - pd.Timedelta(hours=request.lead_time_hours)
        return frame


class OpenMeteoERA5Provider(ReferenceProvider):
    endpoint = "https://archive-api.open-meteo.com/v1/archive"
    source = "open-meteo-era5-seamless"
    model = "era5_seamless"

    def fetch(self, request: WeatherRequest):
        # ERA5 has no native 200 m wind or visibility in this API. They remain null.
        variables = [v for v in SOURCE_VARIABLES if v not in {
            "wind_speed_200m", "wind_direction_200m", "visibility"
        }]
        chunks = []
        for start, end in _month_chunks(request.start_date, request.end_date):
            params = {
                "latitude": ",".join(str(p[1]) for p in request.points),
                "longitude": ",".join(str(p[2]) for p in request.points),
                "start_date": start, "end_date": end, "timezone": "GMT",
                "wind_speed_unit": "ms", "models": self.model,
                "hourly": ",".join(variables),
            }
            payload, _, _ = cached_json(self.endpoint, params, request.cache_dir, f"era5_{start}_{end}")
            chunks.append(_parse(payload, request.points, self.source, self.model))
        return pd.concat(chunks, ignore_index=True)
