import argparse
from pathlib import Path
from src.data.weather_client import OpenMeteoClient


def main():
    parser = argparse.ArgumentParser(description="下载真实天气预报，统一为 UTC 与 SI 单位")
    parser.add_argument("--latitude", type=float, required=True)
    parser.add_argument("--longitude", type=float, required=True)
    parser.add_argument("--height", type=int, default=80)
    parser.add_argument("--days", type=int, default=2)
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--output", type=Path, default=Path("data/weather/weather_forecast.csv"))
    args = parser.parse_args()
    frame = OpenMeteoClient().fetch(args.latitude, args.longitude, args.height, args.days, args.start, args.end)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.output, index=False)
    print(f"Saved {len(frame)} rows to {args.output}")


if __name__ == "__main__":
    main()
