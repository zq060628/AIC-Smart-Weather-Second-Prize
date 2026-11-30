"""Connect the existing terrain/land-cover estimator to workbench forecasts."""
from functools import lru_cache
from pathlib import Path

from src.data.local_field import PhysicsInspiredLocalizer

ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def localizer():
    return PhysicsInspiredLocalizer.from_files(
        ROOT / "data/processed/spatial/local_static_features.parquet",
        ROOT / "config/local_field_v04.yaml")


def localized_forecast(grid, altitude):
    enhanced = localizer().apply(grid, altitude, role="forecast")
    enhanced.scenario_context=dict(wind=float(grid.fields['wind_speed'].mean()),rain=float(grid.fields['rain'].mean()))
    for name in ("valid_time", "information_time", "optimized", "sample_point_count",
                 "provider_grid_point_count", "refresh_interval_seconds", "forecast_batch", "forecast_status", "forecast_age_seconds"):
        if hasattr(grid, name):
            setattr(enhanced, name, getattr(grid, name))
    return enhanced


def spatial_metadata(grid):
    meta = getattr(grid, "localization_metadata", None)
    return {"spatial_weather": meta is not None,
            "spatial_model_version": meta["version"] if meta else None,
            "spatial_model_label": "地形修正估计" if meta else "区域预报",
            "spatial_model_basis": "DEM 地形、OSM 地表与建筑特征；参数化风场估计" if meta else None,
            "independent_local_truth": False if meta else None}
