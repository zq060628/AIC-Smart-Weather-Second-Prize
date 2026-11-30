from datetime import datetime, timezone
import pandas as pd
import requests

from src.data.interpolation import interpolate_wind
from src.data.preprocess import validate_weather


class OpenMeteoClient:
    """Forecast and historical forecast adapter. Network errors never become demo data."""

    def fetch(self, latitude, longitude, height_m=80, days=2, start=None, end=None):
        if height_m not in (10, 60, 80, 100, 120):
            raise ValueError("高度支持 10/60/80/100/120 m")
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError("经纬度超出范围")
        if bool(start) != bool(end):
            raise ValueError("历史数据需同时指定 start 和 end")
        levels = [10, 80] if height_m == 60 else [80, 120] if height_m == 100 else [height_m]
        variables = ["temperature_2m", "relative_humidity_2m", "wind_gusts_10m", "precipitation", "visibility"]
        for level in levels:
            variables += [f"wind_speed_{level}m", f"wind_direction_{level}m"]
        params = dict(latitude=latitude, longitude=longitude, hourly=",".join(variables),
                      wind_speed_unit="ms", timezone="UTC")
        if start:
            url = "https://historical-forecast-api.open-meteo.com/v1/forecast"
            params.update(start_date=start, end_date=end)
        else:
            if not 1 <= days <= 16:
                raise ValueError("预报天数必须在 1—16")
            url = "https://api.open-meteo.com/v1/forecast"
            params["forecast_days"] = days
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        payload = response.json()
        if "hourly" not in payload:
            raise ValueError(f"气象服务未返回 hourly: {payload.get('reason', '未知原因')}")
        return self._frame(payload, latitude, longitude, height_m, levels, historical=bool(start))

    def fetch_region(self, points, days=4):
        """Fetch one consistent multi-location response, shared by all flight heights."""
        if not points or any(not (-90 <= lat <= 90 and -180 <= lon <= 180) for lat, lon in points):
            raise ValueError("区域采样点无效")
        variables = ["temperature_2m", "relative_humidity_2m", "wind_gusts_10m", "precipitation", "visibility"]
        for level in (10, 80, 120):
            variables += [f"wind_speed_{level}m", f"wind_direction_{level}m"]
        response = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": ",".join(str(p[0]) for p in points),
            "longitude": ",".join(str(p[1]) for p in points),
            "hourly": ",".join(variables), "wind_speed_unit": "ms", "timezone": "UTC", "forecast_days": days,
        }, timeout=30)
        response.raise_for_status()
        payloads = response.json()
        if not isinstance(payloads, list) or len(payloads) != len(points):
            raise ValueError("气象服务返回的区域采样点数量不完整")
        retrieved_at = datetime.now(timezone.utc).isoformat()
        frames = []
        for index, ((lat, lon), payload) in enumerate(zip(points, payloads)):
            for height, levels in ((60, [10, 80]), (80, [80]), (100, [80, 120]), (120, [120])):
                frame = self._frame(payload, lat, lon, height, levels)
                frame["point_id"] = f"p{index // 3}_{index % 3}"
                frame["retrieved_at"] = retrieved_at
                frame["provider_latitude"] = payload.get("latitude", lat)
                frame["provider_longitude"] = payload.get("longitude", lon)
                frames.append(frame)
        return pd.concat(frames, ignore_index=True)

    @staticmethod
    def _frame(payload, latitude, longitude, height_m, levels, historical=False):
        if "hourly" not in payload:
            raise ValueError(f"气象服务未返回 hourly: {payload.get('reason', '未知原因')}")
        hourly = pd.DataFrame(payload["hourly"])
        if height_m in (60, 100):
            low, high = levels
            speed, direction = interpolate_wind(hourly[f"wind_speed_{low}m"], hourly[f"wind_direction_{low}m"],
                                                hourly[f"wind_speed_{high}m"], hourly[f"wind_direction_{high}m"],
                                                (height_m - low) / (high - low))
        else:
            speed, direction = hourly[f"wind_speed_{height_m}m"], hourly[f"wind_direction_{height_m}m"]
        frame = pd.DataFrame(dict(time=hourly.time, latitude=latitude, longitude=longitude,
                                  height_m=height_m, wind_speed=speed, wind_direction=direction,
                                  gust=hourly.wind_gusts_10m, rain=hourly.precipitation,
                                  visibility=hourly.visibility, temperature=hourly.temperature_2m,
                                  humidity=hourly.relative_humidity_2m))
        frame["source"] = "open-meteo-historical-forecast" if historical else "open-meteo-forecast"
        frame["retrieved_at"] = datetime.now(timezone.utc).isoformat()
        frame["gust_height_m"] = 10
        frame["height_method"] = f"vector_interpolation_{levels[0]}_{levels[1]}" if len(levels) == 2 else "native"
        return validate_weather(frame)
