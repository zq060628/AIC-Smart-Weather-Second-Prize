from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from src.data.height_semantics import expand_supported_heights
from src.data.providers import (
    IEMMetarVisibilityProvider, OpenMeteoERA5Provider,
    OpenMeteoPreviousRunsProvider, WeatherRequest,
)


def load_validation_config(path):
    with Path(path).open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def sampling_points(config):
    bbox = config["region"]["geographic_bbox"]
    rows, cols = config["region"]["weather_sampling_shape"]
    latitudes = np.linspace(bbox["south"], bbox["north"], rows)
    longitudes = np.linspace(bbox["west"], bbox["east"], cols)
    return [(f"p{r}_{c}", float(lat), float(lon))
            for r, lat in enumerate(latitudes) for c, lon in enumerate(longitudes)]


def strict_time_split(times, train_fraction=.70, validation_fraction=.15, embargo_hours=24):
    unique = pd.DatetimeIndex(pd.to_datetime(pd.Series(times).drop_duplicates(), utc=True)).sort_values()
    if len(unique) < 20:
        raise ValueError("At least 20 unique valid times are required")
    validation_start = unique[int(len(unique) * train_fraction)]
    test_start = unique[int(len(unique) * (train_fraction + validation_fraction))]
    embargo = pd.Timedelta(hours=embargo_hours)
    train_end = validation_start - embargo
    validation_end = test_start - embargo
    labels = pd.Series("embargo", index=unique, dtype="object")
    labels.loc[unique < train_end] = "train"
    labels.loc[(unique >= validation_start) & (unique < validation_end)] = "validation"
    labels.loc[unique >= test_start] = "test"
    manifest = pd.DataFrame({"time": unique, "split": labels.values})
    used = manifest[manifest.split != "embargo"]
    train = used[used.split == "train"].time
    val = used[used.split == "validation"].time
    test = used[used.split == "test"].time
    if min(len(train), len(val), len(test)) == 0:
        raise ValueError("Date range is too short for the requested split and embargo")
    if not (train.max() < val.min() - embargo and val.max() < test.min() - embargo):
        raise AssertionError("Chronological split embargo failed")
    return manifest


def _haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dlat, dlon = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dlat / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlon / 2) ** 2
    return 6371.0088 * 2 * np.arcsin(np.sqrt(a))


def align_forecast_reference(forecast, reference, metar_visibility):
    keys = ["point_id", "time", "height_m"]
    if forecast.duplicated(keys).any() or reference.duplicated(keys).any():
        raise ValueError("Duplicate forecast/reference alignment keys")
    f = forecast.rename(columns={
        "requested_latitude": "latitude", "requested_longitude": "longitude",
        "source_grid_latitude": "forecast_grid_latitude",
        "source_grid_longitude": "forecast_grid_longitude",
        "source_elevation_m": "forecast_grid_elevation_m",
    })
    r = reference.rename(columns={c: f"{c}_reference" for c in [
        "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature", "humidity",
        "source", "source_model", "source_grid_latitude", "source_grid_longitude", "source_elevation_m",
        "wind_source_variable", "wind_source_height_m", "wind_interpolation_method", "wind_derived_flag",
        "gust_source_variable", "gust_source_height_m", "gust_interpolation_method", "gust_derived_flag",
    ]})
    keep_reference = keys + [c for c in r.columns if c.endswith("_reference")]
    paired = f.merge(r[keep_reference], on=keys, how="outer", validate="one_to_one", indicator=True)
    if not (paired._merge == "both").all():
        raise ValueError(f"Forecast/reference exact-key alignment failed: {paired._merge.value_counts().to_dict()}")
    paired = paired.drop(columns="_merge")
    visibility = metar_visibility[["time", "visibility", "source"]].rename(columns={
        "visibility": "visibility_metar", "source": "visibility_source_reference"
    })
    paired = paired.merge(visibility, on="time", how="left", validate="many_to_one")
    paired["visibility_reference"] = paired.visibility_metar
    paired["source_reference"] = paired.source_reference + "+iem-zshc-metar-visibility"
    paired["reference_visibility_alignment"] = np.where(
        paired.visibility_reference.notna(), "exact_utc_hour_station_broadcast", "unavailable")
    paired["location_alignment_method"] = "same_requested_coordinate_provider_grid_sampling"
    paired["source_grid_separation_km"] = _haversine_km(
        paired.forecast_grid_latitude, paired.forecast_grid_longitude,
        paired.source_grid_latitude_reference, paired.source_grid_longitude_reference)
    paired["timezone"] = "UTC"
    paired["pair_usable_model"] = paired[[
        "wind_speed_reference", "gust_reference", "rain_reference"
    ]].notna().all(axis=1)
    paired["pair_usable_full_risk"] = paired.pair_usable_model & paired.visibility_reference.notna()
    paired["source_variable"] = paired.wind_source_variable
    paired["source_height"] = paired.wind_source_height_m
    paired["interpolation_method"] = paired.wind_interpolation_method
    paired["derived_flag"] = paired.wind_derived_flag
    return paired.sort_values(["time", "point_id", "height_m"]).reset_index(drop=True)


def build_real_dataset(config_path, output_dir):
    config_path, output_dir = Path(config_path), Path(output_dir)
    config, points = load_validation_config(config_path), sampling_points(load_validation_config(config_path))
    output_dir.mkdir(parents=True, exist_ok=True)
    period, forecast_cfg, reference_cfg = config["period"], config["forecast"], config["reference"]
    forecast_request = WeatherRequest(points, period["start_date"], period["end_date"],
                                      Path(forecast_cfg["raw_cache_dir"]), forecast_cfg["lead_time_hours"])
    reference_request = WeatherRequest(points, period["start_date"], period["end_date"],
                                       Path(reference_cfg["raw_cache_dir"]), forecast_cfg["lead_time_hours"])
    forecast_source = OpenMeteoPreviousRunsProvider().fetch(forecast_request)
    # Previous Runs does not expose historical visibility. A fixed assumption is
    # kept on the forecast side so reference METAR never leaks into planning.
    forecast_source["visibility"] = 10000.0
    forecast_source["visibility_source"] = "assumed_10000m_provider_unavailable"
    reference_source = OpenMeteoERA5Provider().fetch(reference_request)
    metar = IEMMetarVisibilityProvider().fetch(reference_cfg["visibility_station"], period["start_date"],
                                                period["end_date"], reference_cfg["raw_cache_dir"])
    forecast = expand_supported_heights(forecast_source, "forecast")
    reference = expand_supported_heights(reference_source, "reference")
    paired = align_forecast_reference(forecast, reference, metar)
    split = strict_time_split(paired.time, config["split"]["train_fraction"],
                              config["split"]["validation_fraction"], config["split"]["embargo_hours"])
    paired = paired.merge(split, on="time", how="left", validate="many_to_one")
    paired_path = output_dir / "real_weather_pairs.parquet"
    paired.to_parquet(paired_path, index=False)
    split.to_csv(output_dir / "split_manifest.csv", index=False)

    usable = paired[paired.pair_usable_model & paired.split.ne("embargo")]
    ranges = {name: {"min": float(paired[name].min()), "max": float(paired[name].max())}
              for name in ["wind_speed", "gust", "rain", "visibility", "temperature", "humidity"]
              if paired[name].notna().any()}
    missing = {name: float(paired[name].isna().mean()) for name in [
        "wind_speed", "gust", "rain", "visibility", "wind_speed_reference", "gust_reference",
        "rain_reference", "visibility_reference"]}
    split_ranges = {}
    for name, group in paired[paired.split.ne("embargo")].groupby("split"):
        split_ranges[name] = {"start": group.time.min().isoformat(), "end": group.time.max().isoformat(),
                              "rows": int(len(group)), "unique_times": int(group.time.nunique())}
    quality = {
        "total_rows": int(len(paired)), "usable_model_rows": int(paired.pair_usable_model.sum()),
        "usable_full_risk_rows": int(paired.pair_usable_full_risk.sum()),
        "invalid_sample_count": int((~paired.pair_usable_model).sum()),
        "missing_rate": missing, "variable_ranges": ranges,
        "timestamp_range": {"start": paired.time.min().isoformat(), "end": paired.time.max().isoformat()},
        "train_validation_test_range": split_ranges,
        "altitude_source": config["height_semantics"],
        "interpolation_percentage": float(paired.derived_flag.mean()),
        "reference_120m_extrapolation_percentage": float(
            paired.wind_interpolation_method_reference.eq("vector_linear_extrapolation_10_100").mean()),
        "duplicated_timestamps": int(paired.duplicated(["time", "point_id", "height_m"]).sum()),
        "lead_time_distribution": paired.forecast_lead_time_hours.value_counts().sort_index().to_dict(),
        "source_grid_separation_km": {
            "mean": float(paired.source_grid_separation_km.mean()),
            "max": float(paired.source_grid_separation_km.max()),
        },
        "timezone": "UTC", "location_alignment": "exact request point and valid time; no nearest-time merge",
        "notes": [
            "ERA5-Seamless is reanalysis/reference data, not UAV observation.",
            "ERA5 120 m wind is explicitly extrapolated from 10/100 m vectors.",
            "ZSHC METAR visibility is exact-hour point observation broadcast over the validation box.",
            "Open-Meteo Previous Runs exposes fixed lead offset but not exact forecast initialization time.",
            "Forecast visibility is an explicit 10000 m assumption; METAR visibility is never used on the forecast side.",
        ],
    }
    (output_dir / "data_quality_report.json").write_text(
        json.dumps(quality, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    raw_files = sorted(Path("data/raw").rglob("*.*"))
    manifest = {
        "dataset_version": config["dataset_version"], "created_at": datetime.now(timezone.utc).isoformat(),
        "region": config["region"], "mission": config["mission"],
        "date_range": {"start": period["start_date"], "end": period["end_date"]},
        "forecast_source": forecast_cfg, "reference_source": reference_cfg,
        "variables": config["variables"], "altitudes": config["mission"]["supported_altitudes_m"],
        "lead_time_hours": forecast_cfg["lead_time_hours"], "sample_count": int(len(paired)),
        "usable_sample_count": int(len(usable)), "missing_rate": missing,
        "forecast_initialization_time": "unavailable_by_provider",
        "information_time_definition": "valid_time minus fixed 24-hour Previous Runs offset",
        "split": config["split"], "split_ranges": split_ranges,
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "raw_file_count": len(raw_files),
        "raw_files_sha256": {str(path).replace("\\", "/"): hashlib.sha256(path.read_bytes()).hexdigest()
                             for path in raw_files},
        "notes": quality["notes"],
    }
    (output_dir / "dataset_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return paired, manifest, quality
