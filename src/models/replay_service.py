"""Forecast-only historical inference with complete causal lag context."""
from functools import lru_cache
from pathlib import Path
import json
import pandas as pd
from src.models.hybrid_corrector import ValidationGatedHybridCorrector
from src.models.uncertainty import ResidualDistribution

ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def hybrid_replay_artifacts():
    directory = ROOT / "outputs/spatial/models"
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    model = ValidationGatedHybridCorrector.load(directory / "validation_gated_hybrid.joblib")
    banks = {int(height): ResidualDistribution.load(directory / name)
             for height, name in manifest["residual_banks"].items()}
    return model, banks, manifest


@lru_cache(maxsize=1)
def historical_forecast_rows():
    columns = ["time", "information_time", "point_id", "latitude", "longitude", "height_m", "source",
               "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature", "humidity"]
    frame = pd.read_parquet(ROOT / "data/processed/paired/real_weather_pairs.parquet", columns=columns,
                            filters=[("split", "=", "test")])
    frames=[frame]
    for name in ('winter','summer'):
        path=ROOT/f'outputs/validation/{name}_pairs.parquet'
        if path.exists():frames.append(pd.read_parquet(path,columns=columns))
    spring=ROOT/'outputs/rain/spring_pairs.parquet'
    if spring.exists():frames.append(pd.read_parquet(spring,columns=columns))
    frame=pd.concat(frames,ignore_index=True).drop_duplicates(['time','point_id','height_m']).sort_values(['time','point_id','height_m'])
    frame.time = pd.to_datetime(frame.time, utc=True)
    frame.information_time = pd.to_datetime(frame.information_time, utc=True)
    return frame

@lru_cache(maxsize=1)
def hybrid_replay_forecast():
    frame=historical_forecast_rows()
    # Compute before slicing a snapshot: otherwise lag features silently become zero-imputed.
    # temporal_features uses only past rows, so batching does not read future weather.
    return hybrid_replay_artifacts()[0].predict(frame)
