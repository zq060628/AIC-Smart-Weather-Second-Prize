import numpy as np
import pandas as pd

WEATHER_COLUMNS = ["wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature", "humidity"]
KEYS = ["latitude", "longitude", "height_m"]


def validate_weather(frame):
    """Canonical units: UTC, m/s, degrees FROM north, mm/h, m, Celsius, %."""
    if frame.empty:
        raise ValueError("天气数据不能为空")
    required = ["time", *KEYS, *WEATHER_COLUMNS]
    missing = set(required) - set(frame.columns)
    if missing:
        raise ValueError(f"缺少天气字段: {sorted(missing)}")
    result = frame.copy()
    result["time"] = pd.to_datetime(result["time"], utc=True, errors="raise")
    if result["time"].isna().any():
        raise ValueError("时间不能为空")
    if "issued_at" in result:
        result["issued_at"] = pd.to_datetime(result["issued_at"], utc=True, errors="raise")
        if result.issued_at.isna().any() or (result.issued_at > result.time).any():
            raise ValueError("预报起报时间不能缺失或晚于有效时间")
    numeric = [*KEYS, *WEATHER_COLUMNS]
    result[numeric] = result[numeric].apply(pd.to_numeric, errors="raise")
    if not np.isfinite(result[numeric].to_numpy()).all():
        raise ValueError("天气存在缺失值或非有限数值，请先显式修复")
    if (result[["wind_speed", "gust", "rain", "visibility", "height_m"]] < 0).any().any():
        raise ValueError("速度、降水、能见度和高度不能为负")
    for column, low, high in [("latitude", -90, 90), ("longitude", -180, 180), ("humidity", 0, 100), ("wind_direction", 0, 360)]:
        if not result[column].between(low, high).all():
            raise ValueError(f"{column} 超出允许范围")
    if result.duplicated(["time", *KEYS]).any():
        raise ValueError("时间、位置、高度键重复")
    return result.sort_values([*KEYS, "time"]).reset_index(drop=True)


def temporal_features(frame):
    data = validate_weather(frame)
    features = data[[*KEYS, *WEATHER_COLUMNS]].copy()
    radians = np.deg2rad(features.pop("wind_direction"))
    features["direction_sin"] = np.sin(radians)
    features["direction_cos"] = np.cos(radians)
    features["hour"] = data.time.dt.hour
    features["month"] = data.time.dt.month
    for variable in ["wind_speed", "gust", "rain"]:
        for lag in [1, 2, 3]:
            previous = data.groupby(KEYS)[variable].shift(lag)
            previous_time = data.groupby(KEYS).time.shift(lag)
            # Do not invent history across missing hours or between locations.
            available = (data.time - previous_time) == pd.Timedelta(hours=lag)
            if "issued_at" in data:
                available &= data.groupby(KEYS).issued_at.shift(lag) <= data.issued_at
            features[f"{variable}_lag_{lag}"] = previous.where(available)
        features[f"{variable}_trend"] = data[variable] - features[f"{variable}_lag_1"]
    return data, features
