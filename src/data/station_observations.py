"""Recent point observations used only when available before the decision time."""
from pathlib import Path
from threading import Lock
from functools import lru_cache
import time
import pandas as pd
from src.data.providers.metar import IEMMetarVisibilityProvider
from src.models.trajectory_scenarios import prior_visibility

_lock=Lock();_cache={}
@lru_cache(maxsize=1)
def replay_observations():
    from src.models.trajectory_scenarios import historical_observations,ROOT
    frames=[historical_observations()]
    for name in ('winter','summer'):
        path=ROOT/f'outputs/validation/{name}_observations.parquet'
        if path.exists():frames.append(pd.read_parquet(path,columns=['time','visibility']))
    spring=ROOT/'outputs/rain/spring_observations.parquet'
    if spring.exists():frames.append(pd.read_parquet(spring,columns=['time','visibility']))
    frame=pd.concat(frames,ignore_index=True).drop_duplicates('time');frame.time=pd.to_datetime(frame.time,utc=True)
    return frame.sort_values('time')

def live_visibility(decision_time):
    now=pd.Timestamp.now(tz='UTC');decision=pd.Timestamp(decision_time)
    # A future departure cannot use an as-yet unobserved station report.
    cutoff=min(now,decision)
    with _lock:
        if time.monotonic()-_cache.get('checked',-1e9)>300:
            try:
                frame=IEMMetarVisibilityProvider().fetch('ZSHC',(now-pd.Timedelta(days=1)).date().isoformat(),
                    (now+pd.Timedelta(days=1)).date().isoformat(),Path(__file__).resolve().parents[2]/'data/cache/station'/str(int(time.time()//300)),timeout=8)
                _cache.update(frame=frame,checked=time.monotonic())
            except (ValueError,OSError,KeyError):
                _cache['checked']=time.monotonic()
        frame=_cache.get('frame')
    if frame is None:return None
    observation=prior_visibility(frame,cutoff)
    if observation and (decision-pd.Timestamp(observation['observed_at'])).total_seconds()>5400:return None
    return observation
