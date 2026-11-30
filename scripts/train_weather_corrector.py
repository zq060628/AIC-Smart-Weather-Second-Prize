import argparse
import json
from pathlib import Path
import pandas as pd
from src.data.preprocess import validate_weather
from src.models.weather_corrector import TARGETS, WeatherCorrector
from src.models.model_utils import regression_metrics
from src.models.validation import chronological_split
from src.models.uncertainty import ResidualDistribution

MODEL_KINDS = ["raw", "random_forest", "xgboost", "lightgbm", "temporal_lightgbm"]


def train(frame, kind):
    frame = validate_weather(frame)
    training, validation, test = chronological_split(frame)
    corrector = WeatherCorrector(kind).fit(training)
    # Features may use past forecast values, never reference labels from holdout.
    prediction = corrector.predict(frame)
    val_prediction = prediction.loc[validation.index]
    residual = ResidualDistribution.fit(val_prediction, source="validation-residuals", correction=kind)
    corrector.residual_distribution = residual
    corrector.metadata = dict(training_start=str(training.time.min()), training_end=str(training.time.max()),
                              calibration_end=str(validation.time.max()), split="70/15/15 by valid time",
                              issued_at_checked="issued_at" in frame)
    reports = {}
    for name, partition in [("validation", validation), ("test", test)]:
        corrected = prediction.loc[partition.index]
        reports[name] = {target: {"raw": regression_metrics(partition[f"{target}_reference"], partition[target]),
                                  "corrected": regression_metrics(corrected[f"{target}_reference"], corrected[target])}
                         for target in TARGETS}
    return corrector, dict(model=kind, **corrector.metadata, training_rows=len(training),
                          validation_rows=len(validation), test_rows=len(test),
                          test_start=str(test.time.min()), test_end=str(test.time.max()),
                          residual_rows=len(residual.residuals), partitions=reports,
                          metrics=reports["test"], source=sorted(frame.source.unique().tolist()) if "source" in frame else ["unspecified"],
                          note="参数预先固定；验证集用于残差校准，测试集不参与训练或校准")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--model", choices=MODEL_KINDS, default="temporal_lightgbm")
    parser.add_argument("--compare-all", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("outputs/models/weather_corrector.joblib"))
    args = parser.parse_args()
    frame = pd.read_csv(args.input)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    reports = []
    for kind in MODEL_KINDS if args.compare_all else [args.model]:
        model, report = train(frame, kind)
        path = args.output.with_name(f"{args.output.stem}_{kind}.joblib") if args.compare_all else args.output
        model.save(path)
        model.residual_distribution.save(path.with_suffix(".residuals.json"))
        path.with_suffix(".metrics.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        reports.append(report)
    if args.compare_all:
        rows = [{"model": r["model"], "wind_mae": r["metrics"]["wind_speed"]["corrected"]["mae"],
                 "gust_mae": r["metrics"]["gust"]["corrected"]["mae"], "rain_rmse": r["metrics"]["rain"]["corrected"]["rmse"]} for r in reports]
        pd.DataFrame(rows).to_csv(args.output.parent / "model_comparison.csv", index=False)
    print(json.dumps(reports, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
