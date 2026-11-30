import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import joblib
import numpy as np
import pandas as pd

from src.data.real_dataset import load_validation_config
from src.evaluation.real_backtest import run_scene
from src.models.uncertainty import ResidualDistribution
from src.models.weather_corrector import WeatherCorrector
from src.utils.config import load_config


def _summary(frame):
    metrics = ["route_distance_km", "travel_time_estimate", "mean_reference_risk", "max_reference_risk",
               "unsafe_segment_ratio", "physical_threshold_violation_ratio", "expected_forecast_risk", "uncertainty"]
    rows = []
    for method, group in frame.groupby("method", sort=False):
        valid = group[group.feasible]
        base = {"method": method, "scene_count": len(group), "feasible_count": int(group.feasible.sum()),
                "feasibility_rate": float(group.feasible.mean())}
        for metric in metrics:
            values = valid[metric].dropna()
            base.update({f"{metric}_mean": float(values.mean()) if len(values) else None,
                         f"{metric}_median": float(values.median()) if len(values) else None,
                         f"{metric}_std": float(values.std(ddof=1)) if len(values) > 1 else None,
                         f"{metric}_iqr": float(values.quantile(.75) - values.quantile(.25)) if len(values) else None,
                         f"{metric}_n": int(len(values))})
        rows.append(base)
    return pd.DataFrame(rows)


def _paired(frame):
    shortest = frame[(frame.method == "shortest") & frame.feasible].set_index("scene_id")
    rows = []
    for method in ["weather", "robust"]:
        candidate = frame[(frame.method == method) & frame.feasible].set_index("scene_id")
        common = shortest.index.intersection(candidate.index)
        for scene_id in common:
            base, alt = shortest.loc[scene_id], candidate.loc[scene_id]
            rows.append({
                "scene_id": scene_id, "method": method,
                "risk_reduction_pct": 100 * (1 - alt.mean_reference_risk / base.mean_reference_risk)
                if base.mean_reference_risk > 0 else np.nan,
                "distance_increase_pct": 100 * (alt.route_distance_km / base.route_distance_km - 1)
                if base.route_distance_km > 0 else np.nan,
                "max_risk_reduction_pct": 100 * (1 - alt.max_reference_risk / base.max_reference_risk)
                if base.max_reference_risk > 0 else np.nan,
            })
    detailed = pd.DataFrame(rows)
    summary = []
    for method, group in detailed.groupby("method"):
        row = {"method": method, "paired_n": len(group)}
        for metric in ["risk_reduction_pct", "distance_increase_pct", "max_risk_reduction_pct"]:
            value = group[metric].dropna()
            row.update({f"{metric}_mean": float(value.mean()), f"{metric}_median": float(value.median()),
                        f"{metric}_std": float(value.std(ddof=1)),
                        f"{metric}_iqr": float(value.quantile(.75) - value.quantile(.25))})
        summary.append(row)
    return detailed, pd.DataFrame(summary)


def _route_features(routes, grid, identity):
    features = []
    for method, route in routes.items():
        coordinates = [list(reversed(grid.latlon(node))) for node in route.nodes]
        features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coordinates},
                         "properties": {**identity, "method": method, "feasible": bool(route.feasible),
                                        "path_hash": hashlib.sha256(json.dumps(route.nodes).encode()).hexdigest()}})
    return features


def run_real_backtest(dataset_path, model_dir, output_dir, config_path):
    dataset_path, model_dir, output_dir = Path(dataset_path), Path(model_dir), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    config = load_validation_config(config_path)
    manifest = json.loads((model_dir / "manifest.json").read_text(encoding="utf-8"))
    selected = manifest["selected_model"]
    model = WeatherCorrector.load(model_dir / "models" / "weather_corrector_selected.joblib")
    residuals = {int(height): ResidualDistribution.load(model_dir / path)
                 for height, path in manifest["uncertainty"]["altitude_banks"].items()}
    profile = load_config("uav_profiles.yaml")[config["uav"]["profile"]]
    columns = ["time", "information_time", "point_id", "latitude", "longitude", "height_m", "source",
               "source_reference", "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature",
               "humidity", "wind_speed_reference", "wind_direction_reference", "gust_reference", "rain_reference",
               "visibility_reference", "temperature_reference", "humidity_reference", "pair_usable_full_risk", "split"]
    data = pd.read_parquet(dataset_path, columns=columns)
    data.time = pd.to_datetime(data.time, utc=True)
    data.information_time = pd.to_datetime(data.information_time, utc=True)
    test = data[(data.split == "test") & data.pair_usable_full_risk].copy()
    departure_hour = 6
    candidate = test[test.time.dt.hour == departure_hour]
    dates = sorted(candidate.time.dt.date.unique())[:config["period"]["backtest_days"]]
    test = test[test.time.dt.date.isin(dates) & test.time.dt.hour.eq(departure_hour)]
    if len(dates) != config["period"]["backtest_days"]:
        raise ValueError("Insufficient complete Test dates for 30-day backtest")
    corrected = model.predict(test)
    if selected != model.kind:
        raise ValueError("Selected model metadata does not match model artifact")

    cases, features, path_records = [], [], []
    for (valid_time, height), snapshot in corrected.groupby(["time", "height_m"], sort=True):
        decision_time = snapshot.information_time.iloc[0]
        residual = residuals[int(height)]
        residual.assert_available(decision_time, selected)
        scene_id = f"{valid_time:%Y%m%dT%H%MZ}_h{int(height)}"
        rows, routes, path_hash, forecast_grid, _ = run_scene(snapshot, config, profile, residual)
        identity = {"scene_id": scene_id, "valid_time": valid_time.isoformat(),
                    "decision_time": decision_time.isoformat(), "height_m": int(height)}
        for row in rows:
            row.update(identity)
            row.update({
                "failure_reason": row.pop("failure", ""),
                "route_distance_km": row.get("distance_m", np.nan) / 1000 if row.get("distance_m") is not None else np.nan,
                "travel_time_estimate": row.get("duration_s", np.nan),
                "mean_reference_risk": row.get("reference_mean_risk", np.nan),
                "max_reference_risk": row.get("reference_max_risk", np.nan),
                "unsafe_segment_ratio": row.get("unsafe_segment_fraction", np.nan),
                "physical_threshold_violation_ratio": row.get("physical_limit_fraction", np.nan),
                "expected_forecast_risk": row.get("expected_risk", np.nan),
                "uncertainty": row.get("risk_std", np.nan),
                "planned_path_hash": path_hash,
            })
            cases.append(row)
        features.extend(_route_features(routes, forecast_grid, identity))
        path_records.append({**identity, "planned_path_hash": path_hash})
        if len(path_records) % 20 == 0:
            print(f"Completed {len(path_records)}/120 real scenes", flush=True)
    cases_frame = pd.DataFrame(cases)
    cases_frame.to_csv(output_dir / "cases.csv", index=False)
    (output_dir / "routes.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": features},
                                                            ensure_ascii=False), encoding="utf-8")
    summary = _summary(cases_frame)
    summary.to_csv(output_dir / "summary.csv", index=False)
    paired_detail, paired_summary = _paired(cases_frame)
    paired_detail.to_csv(output_dir / "paired_comparison.csv", index=False)
    paired_summary.to_csv(output_dir / "paired_summary.csv", index=False)
    run_manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(), "dataset": str(dataset_path),
        "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
        "data_mode": "REAL_HISTORICAL", "forecast_source": "Open-Meteo Previous Runs best_match fixed +24h",
        "reference_source": "ERA5-Seamless reanalysis + ZSHC METAR visibility",
        "model": selected, "model_version": "real_models_v1", "dataset_version": config["dataset_version"],
        "risk_model_version": "continuous_risk_v0.2",
        "residual_calibration_version": "real_empirical_joint_bootstrap_by_altitude_v1",
        "days": len(dates), "scene_count": len(path_records), "method_rows": len(cases_frame),
        "date_range": {"start": str(min(dates)), "end": str(max(dates))},
        "departure_hour_utc": departure_hour, "altitudes_m": config["mission"]["supported_altitudes_m"],
        "methods": ["direct", "shortest", "weather", "robust"], "paired_summary": paired_summary.to_dict("records"),
        "planner_receives_reference": False, "reference_loaded_for_evaluation_after_route_freeze": True,
        "limitations": [
            "Simulated mission endpoints; no real logistics route or flight operation.",
            "Departure-time snapshot only; no segment-arrival weather or altitude-switch search.",
            "ERA5 reference is reanalysis, not UAV observation; 120 m wind is extrapolated.",
            "Forecast visibility is assumed 10000 m; reference visibility is one METAR station broadcast spatially.",
            "Risk exceedance frequency is a model score frequency, not accident probability.",
        ],
    }
    (output_dir / "manifest.json").write_text(json.dumps(run_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return run_manifest, summary, paired_summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=Path("data/processed/paired/real_weather_pairs.parquet"))
    parser.add_argument("--models", type=Path, default=Path("outputs/real/models"))
    parser.add_argument("--output", type=Path, default=Path("outputs/real/benchmark"))
    parser.add_argument("--config", type=Path, default=Path("config/validation_mvp.yaml"))
    args = parser.parse_args()
    manifest, summary, paired = run_real_backtest(args.dataset, args.models, args.output, args.config)
    print(json.dumps({"manifest": manifest, "summary": summary.to_dict("records"),
                      "paired": paired.to_dict("records")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
