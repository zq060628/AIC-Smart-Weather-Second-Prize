import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd

from src.models.hybrid_corrector import ValidationGatedHybridCorrector, select_models_by_target
from src.models.model_utils import regression_metrics
from src.models.uncertainty import ResidualDistribution
from src.models.weather_corrector import TARGETS, WeatherCorrector


def _coverage(validation_prediction, test_prediction):
    rows = []
    for variable in ["wind_speed", "gust", "rain", "visibility"]:
        validation_residual = (validation_prediction[f"{variable}_reference"] - validation_prediction[variable]).dropna()
        test_valid = test_prediction[[variable, f"{variable}_reference"]].dropna()
        for nominal in (.80, .90, .95):
            alpha = (1 - nominal) / 2
            low, high = validation_residual.quantile([alpha, 1 - alpha])
            covered = test_valid[f"{variable}_reference"].between(test_valid[variable] + low,
                                                                    test_valid[variable] + high)
            rows.append({"variable": variable, "nominal_coverage": nominal,
                         "empirical_test_coverage": float(covered.mean()), "n": int(len(covered)),
                         "residual_lower": float(low), "residual_upper": float(high),
                         "calibration_partition": "validation", "evaluation_partition": "test"})
    return pd.DataFrame(rows)


def build(model_dir=Path("outputs/real/models"), dataset=Path("data/processed/paired/real_weather_pairs.parquet"),
          output=Path("outputs/spatial/models")):
    model_dir, dataset, output = Path(model_dir), Path(dataset), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    metrics = pd.read_csv(model_dir / "metrics_by_variable.csv")
    winners = select_models_by_target(metrics)
    components = {name: WeatherCorrector.load(model_dir / "models" / f"weather_corrector_{name}.joblib")
                  for name in set(winners.values())}
    hybrid = ValidationGatedHybridCorrector(winners, components, {
        "selection_partition": "validation", "selection_metric": "MAE independently per target",
        "test_labels_used": False, "created_at": datetime.now(timezone.utc).isoformat(),
    })

    columns = ["time", "information_time", "latitude", "longitude", "height_m", "source", "source_reference",
               "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature", "humidity",
               "wind_speed_reference", "wind_direction_reference", "gust_reference", "rain_reference",
               "visibility_reference", "temperature_reference", "humidity_reference", "pair_usable_model", "split"]
    frame = pd.read_parquet(dataset, columns=columns)
    frame.time = pd.to_datetime(frame.time, utc=True)
    frame.information_time = pd.to_datetime(frame.information_time, utc=True)
    reports = []
    predictions = {}
    for partition in ["validation", "test"]:
        part = frame[(frame.split == partition) & frame.pair_usable_model]
        prediction = hybrid.predict(part)
        predictions[partition] = prediction
        for target in TARGETS:
            reports.append({"partition": partition, "variable": target,
                            "selected_model": winners[target], "n": len(prediction),
                            **regression_metrics(prediction[f"{target}_reference"], prediction[target])})
    pd.DataFrame(reports).to_csv(output / "hybrid_metrics.csv", index=False)
    model_path = output / "validation_gated_hybrid.joblib"
    hybrid.save(model_path)
    _coverage(predictions["validation"], predictions["test"]).to_csv(
        output / "uncertainty_calibration.csv", index=False)

    full = ["wind_speed", "gust", "rain", "visibility", "wind_direction"]
    calibration = predictions["validation"].dropna(subset=[f"{v}_reference" for v in full])
    banks = {}
    for altitude, group in calibration.groupby("height_m"):
        residual = ResidualDistribution.fit(group, source="real-validation-residuals", correction=hybrid.kind)
        residual.metadata.update({"version": "hybrid_empirical_bootstrap_by_altitude_v1",
                                  "height_m": int(altitude), "models_by_target": winners,
                                  "test_labels_used": False})
        name = f"hybrid_residual_h{int(altitude)}.json"
        residual.save(output / name)
        banks[str(int(altitude))] = name
    manifest = {"version": "validation_gated_hybrid_v1", "models_by_target": winners,
                "selection_partition": "validation", "test_labels_used": False,
                "residual_banks": banks, "dataset": str(dataset),
                "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
                "uncertainty_calibration": "uncertainty_calibration.csv",
                "uncertainty_calibration_partition": "validation",
                "uncertainty_evaluation_partition": "test",
                "note": "AI correction is used only for variables where it wins on Validation."}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest, pd.DataFrame(reports)


if __name__ == "__main__":
    manifest, report = build()
    print(json.dumps({"manifest": manifest, "test": report[report.partition == "test"].to_dict("records")},
                     ensure_ascii=False, indent=2))
