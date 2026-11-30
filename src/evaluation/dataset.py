"""Strict import of spatial forecast/reference CSVs for real-data replay."""
import numpy as np
import pandas as pd
from src.data.preprocess import validate_weather, WEATHER_COLUMNS
from src.planner.grid import WeatherGrid


def read_spatial_csv(path, forecast=False):
    frame = validate_weather(pd.read_csv(path))
    required = {"row", "col", "source"} | ({"issued_at"} if forecast else set())
    if not required <= set(frame):
        raise ValueError(f"回测 CSV 缺少字段: {sorted(required - set(frame))}")
    if frame.source.isna().any() or (frame.source.astype(str).str.strip() == "").any():
        raise ValueError("必须显式标记数据来源")
    for key in ("row", "col"):
        values = pd.to_numeric(frame[key], errors="raise")
        if not np.isfinite(values).all() or (values < 0).any() or (values % 1 != 0).any():
            raise ValueError("网格行列必须是非负整数")
        frame[key] = values.astype(int)
    if frame.duplicated(["time", "height_m", "row", "col"]).any():
        raise ValueError("同一快照网格节点重复；每个有效时间仅选一个固定提前量预报")
    return frame


def snapshot_grid(frame, geometry, residual=None):
    n = geometry["grid_size"]
    if len(frame) != n * n or frame.row.max() != n - 1 or frame.col.max() != n - 1:
        raise ValueError("每个时间/高度必须提供完整网格；不自动补造缺失天气")
    if frame.source.nunique() != 1:
        raise ValueError("一个天气快照应有唯一可追溯的来源标记")
    fields = {}
    for variable in WEATHER_COLUMNS:
        array = np.empty((n, n))
        array[frame.row.to_numpy(), frame.col.to_numpy()] = frame[variable]
        fields[variable] = array
    grid = WeatherGrid(fields, geometry["cell_size_m"], geometry["latitude"], geometry["longitude"],
                       source=str(frame.source.iloc[0]), residual_model=residual)
    for record in frame.itertuples():
        lat, lon = grid.latlon((record.row, record.col))
        if not (abs(lat - record.latitude) < 1e-5 and abs(lon - record.longitude) < 1e-5):
            raise ValueError("CSV 经纬度与配置的局部网格不一致")
    if "blocked" in frame:
        if not frame.blocked.isin([0, 1, True, False]).all():
            raise ValueError("blocked 只能取 0/1")
        grid.blocked = {(int(r.row), int(r.col)) for r in frame.itertuples() if bool(r.blocked)}
    return grid
