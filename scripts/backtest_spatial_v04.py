import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd

from scripts.backtest_real import _route_features, _summary
from src.data.local_field import PhysicsInspiredLocalizer
from src.data.real_dataset import load_validation_config
from src.evaluation.real_backtest import run_localized_scene
from src.evaluation.statistics import block_bootstrap_mean
from src.models.hybrid_corrector import ValidationGatedHybridCorrector
from src.models.uncertainty import ResidualDistribution
from src.risk.probabilistic import RiskEvaluator
from src.utils.config import load_config
from src.utils.geo import bearing


def _paired(cases):
    shortest = cases[(cases.method == "shortest") & cases.feasible].set_index("scene_id")
    details = []
    for method in ["weather", "robust"]:
        candidate = cases[(cases.method == method) & cases.feasible].set_index("scene_id")
        for scene_id in shortest.index.intersection(candidate.index):
            base, alt = shortest.loc[scene_id], candidate.loc[scene_id]
            details.append({
                "scene_id": scene_id, "block_date": alt.block_date, "method": method,
                "path_differs_from_shortest": bool(alt.method_path_hash != base.method_path_hash),
                "risk_reduction_pct": 100 * (1 - alt.mean_reference_risk / base.mean_reference_risk)
                if base.mean_reference_risk > 0 else np.nan,
                "distance_increase_pct": 100 * (alt.route_distance_km / base.route_distance_km - 1)
                if base.route_distance_km > 0 else np.nan,
                "max_risk_reduction_pct": 100 * (1 - alt.max_reference_risk / base.max_reference_risk)
                if base.max_reference_risk > 0 else np.nan,
            })
    detail = pd.DataFrame(details)
    summaries, cis = [], []
    for method, group in detail.groupby("method", sort=False):
        row = {"method": method, "paired_n": len(group), "paired_day_blocks": group.block_date.nunique(),
               "differentiated_path_count": int(group.path_differs_from_shortest.sum()),
               "differentiated_path_rate": float(group.path_differs_from_shortest.mean())}
        for metric in ["risk_reduction_pct", "distance_increase_pct", "max_risk_reduction_pct"]:
            values = group[metric].dropna()
            row.update({f"{metric}_mean": float(values.mean()), f"{metric}_median": float(values.median()),
                        f"{metric}_std": float(values.std(ddof=1)),
                        f"{metric}_iqr": float(values.quantile(.75) - values.quantile(.25))})
            ci = block_bootstrap_mean(group, metric, "block_date")
            cis.append({"method": method, "metric": metric, "resampling_unit": "UTC date", **ci})
        summaries.append(row)
    return detail, pd.DataFrame(summaries), pd.DataFrame(cis)


def run():
    dataset = ROOT / "data/processed/paired/real_weather_pairs.parquet"
    model_dir = ROOT / "outputs/spatial/models"
    output = ROOT / "outputs/spatial/benchmark"
    output.mkdir(parents=True, exist_ok=True)
    config = load_validation_config(ROOT / "config/validation_mvp.yaml")
    model_manifest = json.loads((model_dir / "manifest.json").read_text(encoding="utf-8"))
    model = ValidationGatedHybridCorrector.load(model_dir / "validation_gated_hybrid.joblib")
    residuals = {int(height): ResidualDistribution.load(model_dir / name)
                 for height, name in model_manifest["residual_banks"].items()}
    localizer = PhysicsInspiredLocalizer.from_files(
        ROOT / "data/processed/spatial/local_static_features.parquet", ROOT / "config/local_field_v04.yaml")
    profile = load_config("uav_profiles.yaml")[config["uav"]["profile"]]
    columns = ["time", "information_time", "point_id", "latitude", "longitude", "height_m", "source",
               "source_reference", "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature",
               "humidity", "wind_speed_reference", "wind_direction_reference", "gust_reference", "rain_reference",
               "visibility_reference", "temperature_reference", "humidity_reference", "pair_usable_full_risk", "split"]
    data = pd.read_parquet(dataset, columns=columns)
    data.time = pd.to_datetime(data.time, utc=True)
    data.information_time = pd.to_datetime(data.information_time, utc=True)
    test = data[(data.split == "test") & data.pair_usable_full_risk].copy()
    # Predict on the full chronological Test partition so temporal features only use
    # already available adjacent history; Test labels remain excluded from prediction.
    corrected_test = model.predict(test)
    departure_hour = 6
    candidates = corrected_test[corrected_test.time.dt.hour == departure_hour]
    dates = sorted(candidates.time.dt.date.unique())[:config["period"]["backtest_days"]]
    selected = candidates[candidates.time.dt.date.isin(dates)]
    if len(dates) != config["period"]["backtest_days"]:
        raise ValueError("Insufficient complete Test dates for 30-day spatial backtest")

    cases, features, field_rows = [], [], []
    start = tuple(config["mission"]["start_point"]["grid"])
    goal = tuple(config["mission"]["end_point"]["grid"])
    for index, ((valid_time, height), snapshot) in enumerate(selected.groupby(["time", "height_m"], sort=True), 1):
        decision_time = snapshot.information_time.iloc[0]
        residual = residuals[int(height)]
        residual.assert_available(decision_time, model.kind)
        rows, routes, path_hash, forecast_grid, _ = run_localized_scene(
            snapshot, config, profile, residual, localizer)
        scene_id = f"{valid_time:%Y%m%dT%H%MZ}_h{int(height)}"
        identity = {"scene_id": scene_id, "valid_time": valid_time.isoformat(),
                    "decision_time": decision_time.isoformat(), "height_m": int(height)}
        shortest_nodes = routes["shortest"].nodes if "shortest" in routes else None
        for row in rows:
            route = routes.get(row["method"])
            method_hash = hashlib.sha256(json.dumps(route.nodes).encode()).hexdigest() if route else ""
            row.update(identity)
            row.update({
                "block_date": str(valid_time.date()), "failure_reason": row.pop("failure", ""),
                "route_distance_km": row.get("distance_m", np.nan) / 1000 if row.get("distance_m") is not None else np.nan,
                "travel_time_estimate": row.get("duration_s", np.nan),
                "mean_reference_risk": row.get("reference_mean_risk", np.nan),
                "max_reference_risk": row.get("reference_max_risk", np.nan),
                "unsafe_segment_ratio": row.get("unsafe_segment_fraction", np.nan),
                "physical_threshold_violation_ratio": row.get("physical_limit_fraction", np.nan),
                "expected_forecast_risk": row.get("expected_risk", np.nan),
                "uncertainty": row.get("risk_std", np.nan), "planned_path_hash": path_hash,
                "method_path_hash": method_hash,
                "path_differs_from_shortest": bool(route and shortest_nodes is not None and route.nodes != shortest_nodes),
            })
            cases.append(row)
        features.extend(_route_features(routes, forecast_grid, identity))
        heading = bearing(start, goal)
        risk = RiskEvaluator(forecast_grid, profile, config["risk"]["weights"], config["risk"]["critical"]).surface(heading)
        factors = localizer.factors(forecast_grid, int(height))
        field_rows.append({**identity, "heading_deg": heading,
                           "background_wind_std": float(snapshot.wind_speed.std(ddof=0)),
                           "localized_wind_spatial_std": float(forecast_grid.fields["wind_speed"].std()),
                           "localized_risk_spatial_std": float(risk["mean"].std()),
                           "combined_factor_min": float(factors["combined"].min()),
                           "combined_factor_max": float(factors["combined"].max()),
                           "combined_factor_std": float(factors["combined"].std())})
        if index % 20 == 0:
            print(f"Completed {index}/120 spatial scenes", flush=True)

    cases_frame = pd.DataFrame(cases)
    cases_frame.to_csv(output / "cases.csv", index=False)
    pd.DataFrame(field_rows).to_csv(output / "spatial_field_diagnostics.csv", index=False)
    (output / "routes.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": features},
                                                         ensure_ascii=False), encoding="utf-8")
    summary = _summary(cases_frame)
    summary.to_csv(output / "summary.csv", index=False)
    paired, paired_summary, bootstrap = _paired(cases_frame)
    paired.to_csv(output / "paired_comparison.csv", index=False)
    paired_summary.to_csv(output / "paired_summary.csv", index=False)
    bootstrap.to_csv(output / "block_bootstrap_ci.csv", index=False)
    static_manifest = json.loads((ROOT / "data/processed/spatial/local_static_features_manifest.json").read_text(encoding="utf-8"))
    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(), "version": "spatial_v04_physics_inspired",
        "data_mode": "REAL_HISTORICAL_WITH_MODEL_ASSISTED_LOCALIZATION",
        "dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
        "static_feature_sha256": static_manifest["feature_sha256"], "models_by_target": model.models_by_target,
        "model_sha256": model_manifest["model_sha256"],
        "selection_partition": "validation", "test_labels_used_for_model_or_parameters": False,
        "days": len(dates), "scene_count": len(field_rows), "method_rows": len(cases_frame),
        "date_range": {"start": str(min(dates)), "end": str(max(dates))}, "departure_hour_utc": departure_hour,
        "methods": ["direct", "shortest", "weather", "robust"],
        "paired_summary": paired_summary.to_dict("records"), "bootstrap_resampling_unit": "UTC date",
        "planner_receives_reference": False, "reference_loaded_for_evaluation_after_route_freeze": True,
        "localization_parameters_fixed_before_route_backtest": True,
        "independent_high_resolution_local_truth": False,
        "limitations": [
            "The same assumed physics-inspired static localization is applied to independent forecast and reference backgrounds.",
            "Localized reference fields are not observations and cannot establish real local-wind accuracy or causal route benefit.",
            "OSM completeness varies; most building footprints and heights use documented proxies/defaults.",
            "Fixed altitude and departure-time snapshot only; simulated mission endpoints.",
            "Risk-score exceedance frequency is not accident probability.",
        ],
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"manifest": manifest, "summary": summary.to_dict("records"),
                      "paired": paired_summary.to_dict("records")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run()
