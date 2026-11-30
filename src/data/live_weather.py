"""Regional forecast snapshots with a shared, short-lived provider response."""
from threading import Lock
from time import monotonic
from pathlib import Path
import time
from src.data.forecast_store import ForecastStore

import numpy as np
import pandas as pd

from src.data.weather_client import OpenMeteoClient
from src.evaluation.real_backtest import snapshot_to_grid


def forecast_time(hour, now=None):
    if not 0 <= hour <= 47:
        raise ValueError("实时预报时刻须在未来 48 个整点内")
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    return now.ceil("h") + pd.Timedelta(hours=hour)


class RegionalForecast:
    def __init__(self, client=None, ttl=300, clock=monotonic, cache_dir=None, wall_clock=time.time):
        self.client = client or OpenMeteoClient()
        self.ttl, self.clock = ttl, clock
        self._lock = Lock()
        self._frame = None
        self._key = None
        self._loaded = 0
        self.store=ForecastStore(cache_dir,wall_clock) if cache_dir is not None else None
        self._status='fresh';self._age=0

    def snapshot(self, config, altitude, hour, force=False, now=None):
        target = forecast_time(hour, now)
        bbox = config["region"]["geographic_bbox"]
        points = [(float(lat), float(lon)) for lat in np.linspace(bbox["south"], bbox["north"], 3)
                  for lon in np.linspace(bbox["west"], bbox["east"], 3)]
        key = tuple(points)
        with self._lock:
            missing_time = self._frame is None or not self._frame.time.eq(target).any()
            expired_fallback = self.store is not None and self._status=='cached_after_error' and self._age+self.clock()-self._loaded>self.store.max_age
            if force or self._key != key or missing_time or expired_fallback or self.clock() - self._loaded >= self.ttl:
                # Commit a cache entry only after validating every point and height at the requested hour.
                def validate(frame):
                    selected=frame[frame.time.eq(target)]
                    if len(selected)!=36 or selected.duplicated(['point_id','height_m']).any():
                        raise ValueError(f"区域预报缺少 {target.isoformat()} 的完整气象数据，请刷新重试")
                if self.store:
                    frame,self._status,self._age=self.store.fetch(points,self.client.fetch_region,validate,self.ttl,force)
                else:
                    frame=self.client.fetch_region(points);validate(frame)
                self._frame, self._key, self._loaded = frame, key, self.clock()
            selected = self._frame[self._frame.time.eq(target) & self._frame.height_m.eq(altitude)].copy()
            selected.attrs['forecast_batch']=self._frame
            selected.attrs['forecast_status']=self._status
            selected.attrs['forecast_age_seconds']=self._age+max(0,self.clock()-self._loaded)
        if len(selected) != 9:
            raise ValueError("区域预报采样点不完整")
        return selected, target

    def grid(self, config, altitude, hour, residual, force=False, now=None):
        snapshot, target = self.snapshot(config, altitude, hour, force, now)
        grid = snapshot_to_grid(snapshot, config, residual=residual)
        grid.source = "open-meteo-live-regional-3x3"
        grid.valid_time = target
        grid.information_time = pd.Timestamp(snapshot.retrieved_at.iloc[0])
        grid.sample_point_count = 9
        grid.provider_grid_point_count = len(snapshot[["provider_latitude", "provider_longitude"]].drop_duplicates())
        grid.refresh_interval_seconds = self.ttl
        grid.forecast_batch=snapshot.attrs['forecast_batch']
        grid.forecast_status=snapshot.attrs['forecast_status']
        grid.forecast_age_seconds=snapshot.attrs['forecast_age_seconds']
        return grid


regional_forecast = RegionalForecast(cache_dir=Path(__file__).resolve().parents[2]/'.cache/live_forecast')
