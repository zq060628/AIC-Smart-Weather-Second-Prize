import argparse
from pathlib import Path
import pandas as pd
from src.data.preprocess import KEYS, validate_weather
from src.models.weather_corrector import TARGETS


def build_dataset(forecast, reference):
    forecast, reference = validate_weather(forecast), validate_weather(reference)
    join = ["time", *KEYS]
    reference_columns = TARGETS + ["visibility", "wind_direction"]
    if "source" in reference:
        reference_columns += ["source"]
    paired = forecast.merge(reference[join + reference_columns].rename(columns={t: f"{t}_reference" for t in reference_columns}),
                            on=join, how="inner", validate="one_to_one")
    if paired.empty:
        raise ValueError("预报与参考状态没有匹配的 UTC 时间、坐标和高度")
    return paired


def main():
    parser = argparse.ArgumentParser(description="将预报与独立参考状态按时空键配对；参考数据需先转换为统一格式")
    parser.add_argument("--forecast", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--output", type=Path, default=Path("data/processed/training.csv"))
    args = parser.parse_args()
    frame = build_dataset(pd.read_csv(args.forecast), pd.read_csv(args.reference))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.output, index=False)
    print(f"Saved {len(frame)} paired rows")


if __name__ == "__main__":
    main()
