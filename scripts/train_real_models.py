import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import joblib
import numpy as np
import pandas as pd

from src.models.model_utils import regression_metrics
from src.models.uncertainty import ResidualDistribution
from src.models.weather_corrector import TARGETS, WeatherCorrector


MODEL_KINDS = ["raw", "random_forest", "xgboost", "lightgbm", "temporal_lightgbm"]


def _assert_split(frame):
    required = {"train", "validation", "test"}
    actual = set(frame.split.dropna())
    if not required <= actual:
        raise ValueError(f"Dataset lacks locked partitions: {sorted(required - actual)}")
    parts = {name: frame[frame.split == name] for name in required}
    for name, part in parts.items():
        if part.empty:
            raise ValueError(f"Empty {name} partition")
    if not (parts["train"].time.max() < parts["validation"].information_time.min() and
            parts["validation"].time.max() < parts["test"].information_time.min()):
        raise ValueError("Information-time embargo is not satisfied")
    return parts


def _metric_rows(model_name, partition_name, truth, prediction, group=None, group_value=None):
    rows = []
    for target in TARGETS:
        values = regression_metrics(truth[f"{target}_reference"], prediction[target])
        rows.append({"model": model_name, "partition": partition_name, "variable": target,
                     "group": group or "all", "group_value": group_value or "all", **values,
                     "n": len(truth)})
    return rows


def _event_label(frame):
    labels = np.full(len(frame), "nominal", dtype=object)
    labels[frame.rain_reference.to_numpy() >= 1.0] = "rain_ge_1mm_h"
    labels[frame.wind_speed_reference.to_numpy() >= 8.0] = "wind_ge_8m_s"
    return labels


def _residual_diagnostics(validation_prediction):
    rows = []
    for variable in ["wind_speed", "gust", "rain", "visibility"]:
        residual = validation_prediction[f"{variable}_reference"] - validation_prediction[variable]
        valid = residual.notna() & validation_prediction[variable].notna()
        x, r = validation_prediction.loc[valid, variable], residual[valid]
        groups = [("all", "all", r)]
        for altitude, index in validation_prediction.loc[valid].groupby("height_m").groups.items():
            groups.append(("altitude", str(int(altitude)), residual.loc[index]))
        regimes = pd.Series("dry_low_wind", index=validation_prediction.index)
        regimes.loc[validation_prediction.rain_reference >= 1.0] = "rain_ge_1mm_h"
        regimes.loc[validation_prediction.wind_speed_reference >= 8.0] = "wind_ge_8m_s"
        for regime, index in regimes.loc[valid].groupby(regimes.loc[valid]).groups.items():
            groups.append(("weather_regime", str(regime), residual.loc[index]))
        magnitude = pd.qcut(x, q=4, duplicates="drop")
        for interval, index in magnitude.groupby(magnitude, observed=True).groups.items():
            groups.append(("forecast_magnitude_quartile", str(interval), residual.loc[index]))
        for scope, value, sample in groups:
            rows.append({
                "variable": variable, "scope": scope, "scope_value": value, "n": int(sample.count()),
                "mean": float(sample.mean()), "std": float(sample.std(ddof=1)),
                "skewness": float(sample.skew()), "excess_kurtosis": float(sample.kurt()),
                "forecast_magnitude_correlation": float(x.corr(r)) if scope == "all" else np.nan,
            })
    return pd.DataFrame(rows)


def _coverage(validation_prediction, test_prediction):
    rows = []
    for variable in ["wind_speed", "gust", "rain", "visibility"]:
        val_residual = (validation_prediction[f"{variable}_reference"] - validation_prediction[variable]).dropna()
        test_valid = test_prediction[[variable, f"{variable}_reference"]].dropna()
        for nominal in (0.80, 0.90, 0.95):
            alpha = (1 - nominal) / 2
            low, high = val_residual.quantile([alpha, 1 - alpha])
            lower = test_valid[variable] + low
            upper = test_valid[variable] + high
            covered = test_valid[f"{variable}_reference"].between(lower, upper)
            rows.append({"variable": variable, "nominal_coverage": nominal,
                         "empirical_test_coverage": float(covered.mean()), "n": int(len(covered)),
                         "residual_lower": float(low), "residual_upper": float(high),
                         "calibration_partition": "validation", "evaluation_partition": "test"})
    return pd.DataFrame(rows)


def train_real_models(dataset_path, output_dir):
    dataset_path, output_dir = Path(dataset_path), Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    model_dir = output_dir / "models"
    model_dir.mkdir(exist_ok=True)
    training_columns = [
        "time", "information_time", "latitude", "longitude", "height_m", "source", "source_reference",
        "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature", "humidity",
        "wind_speed_reference", "wind_direction_reference", "gust_reference", "rain_reference",
        "visibility_reference", "temperature_reference", "humidity_reference",
        "pair_usable_model", "split",
    ]
    frame = pd.read_parquet(dataset_path, columns=training_columns)
    frame["time"] = pd.to_datetime(frame.time, utc=True)
    frame["information_time"] = pd.to_datetime(frame.information_time, utc=True)
    frame = frame[frame.pair_usable_model & frame.split.ne("embargo")].copy()
    parts = _assert_split(frame)

    comparison, metrics, by_altitude, by_event = [], [], [], []
    models, validation_predictions, test_predictions = {}, {}, {}
    raw_validation_mae = None
    for kind in MODEL_KINDS:
        model = WeatherCorrector(kind).fit(parts["train"])
        model.metadata = {
            "dataset": str(dataset_path), "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
            "training_start": parts["train"].time.min().isoformat(),
            "training_end": parts["train"].time.max().isoformat(),
            "validation_start": parts["validation"].time.min().isoformat(),
            "test_start": parts["test"].time.min().isoformat(),
            "split": "locked chronological 70/15/15 with 24h information embargo",
            "fit_partition": "train only", "random_seed": 42,
        }
        validation_prediction = model.predict(parts["validation"])
        test_prediction = model.predict(parts["test"])
        models[kind] = model
        validation_predictions[kind] = validation_prediction
        test_predictions[kind] = test_prediction
        joblib.dump(model, model_dir / f"weather_corrector_{kind}.joblib")

        val_rows = _metric_rows(kind, "validation", validation_prediction, validation_prediction)
        test_rows = _metric_rows(kind, "test", test_prediction, test_prediction)
        metrics.extend(val_rows + test_rows)
        val_mae = {row["variable"]: row["mae"] for row in val_rows}
        test_metric = {row["variable"]: row for row in test_rows}
        if kind == "raw":
            raw_validation_mae = val_mae
        normalized = np.mean([val_mae[t] / raw_validation_mae[t] for t in TARGETS])
        comparison.append({
            "model": kind, "validation_normalized_mae": float(normalized),
            **{f"validation_{t}_mae": val_mae[t] for t in TARGETS},
            **{f"test_{t}_{m}": test_metric[t][m] for t in TARGETS for m in ["mae", "rmse", "bias", "r2"]},
        })
        for altitude, truth in parts["test"].groupby("height_m"):
            prediction = test_prediction[test_prediction.height_m == altitude]
            by_altitude.extend(_metric_rows(kind, "test", prediction, prediction, "height_m", str(int(altitude))))
        labelled = test_prediction.assign(weather_event=_event_label(test_prediction))
        for event, prediction in labelled.groupby("weather_event"):
            by_event.extend(_metric_rows(kind, "test", prediction, prediction, "weather_event", event))

    comparison_frame = pd.DataFrame(comparison).sort_values("validation_normalized_mae")
    selected = str(comparison_frame.iloc[0].model)
    selected_validation = validation_predictions[selected]
    selected_test = test_predictions[selected]
    full_columns = ["wind_speed", "gust", "rain", "visibility", "wind_direction"]
    calibration = selected_validation.dropna(subset=[f"{v}_reference" for v in full_columns]).copy()
    residual = ResidualDistribution.fit(calibration, source="real-validation-residuals", correction=selected)
    residual.metadata.update({
        "version": "real_empirical_joint_bootstrap_v1", "selection_partition": "validation",
        "selected_model": selected, "test_labels_used": False,
        "method": "empirical joint-row bootstrap; no Gaussian assumption",
    })
    residual.save(output_dir / "real_residual_distribution.json")
    altitude_residuals = {}
    for altitude, group in calibration.groupby("height_m"):
        bank = ResidualDistribution.fit(group, source="real-validation-residuals", correction=selected)
        bank.metadata.update({
            "version": "real_empirical_joint_bootstrap_by_altitude_v1", "selection_partition": "validation",
            "selected_model": selected, "test_labels_used": False, "height_m": int(altitude),
            "method": "empirical joint-row bootstrap conditioned on flight altitude; no Gaussian assumption",
        })
        name = f"real_residual_distribution_h{int(altitude)}.json"
        bank.save(output_dir / name)
        altitude_residuals[str(int(altitude))] = name
    models[selected].residual_distribution = residual
    joblib.dump(models[selected], model_dir / "weather_corrector_selected.joblib")

    pd.DataFrame(comparison).sort_values("validation_normalized_mae").to_csv(output_dir / "model_comparison.csv", index=False)
    pd.DataFrame(metrics).to_csv(output_dir / "metrics_by_variable.csv", index=False)
    pd.DataFrame(by_altitude).to_csv(output_dir / "metrics_by_altitude.csv", index=False)
    pd.DataFrame(by_event).to_csv(output_dir / "metrics_by_weather_event.csv", index=False)
    diagnostics = _residual_diagnostics(selected_validation)
    diagnostics.to_csv(output_dir / "residual_diagnostics.csv", index=False)
    coverage = _coverage(selected_validation, selected_test)
    coverage.to_csv(output_dir / "uncertainty_calibration.csv", index=False)

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(), "dataset": str(dataset_path),
        "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
        "models": MODEL_KINDS, "selected_model": selected,
        "selection_rule": "lowest mean validation MAE divided by Raw validation MAE across wind/gust/rain",
        "train_rows": len(parts["train"]), "validation_rows": len(parts["validation"]),
        "test_rows": len(parts["test"]),
        "ranges": {name: {"start": part.time.min().isoformat(), "end": part.time.max().isoformat()}
                   for name, part in parts.items()},
        "information_time_checks": {
            "max_train_valid_before_min_validation_information": True,
            "max_validation_valid_before_min_test_information": True,
        },
        "uncertainty": {**residual.metadata,
                        "version": "real_empirical_joint_bootstrap_by_altitude_v1",
                        "altitude_banks": altitude_residuals,
                        "diagnostic_reason": "Validation wind residual std varies by altitude; rain residuals are heavy-tailed."},
        "test_role": "locked final evaluation only",
        "labels": {"forecast": "real fixed-lead historical forecast",
                   "reference": "ERA5-Seamless reanalysis plus point METAR visibility"},
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    legacy = ROOT / "outputs" / "models" / "real"
    legacy.mkdir(parents=True, exist_ok=True)
    for path in output_dir.glob("*.csv"):
        shutil.copy2(path, legacy / path.name)
    shutil.copy2(output_dir / "manifest.json", legacy / "manifest.json")
    return manifest, comparison_frame, coverage


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=Path("data/processed/paired/real_weather_pairs.parquet"))
    parser.add_argument("--output", type=Path, default=Path("outputs/real/models"))
    args = parser.parse_args()
    manifest, comparison, coverage = train_real_models(args.dataset, args.output)
    print(json.dumps({"selected_model": manifest["selected_model"],
                      "comparison": comparison.to_dict("records"),
                      "coverage": coverage.to_dict("records")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
