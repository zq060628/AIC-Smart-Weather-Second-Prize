"""Generate labeled synthetic samples solely for exercising all model baselines."""
import numpy as np
from src.data.demo import demo_weather
from src.utils.config import ROOT, load_config
from scripts.build_dataset import build_dataset


def main():
    rng = np.random.default_rng(2026)
    config = dict(load_config()["demo"], start_time="2026-01-01T00:00:00Z")
    forecast = demo_weather(config, hours=240)
    forecast["source"] = "synthetic-training-forecast"
    reference = forecast.copy()
    reference["source"] = "synthetic-training-reference"
    for variable, bias, noise in [("wind_speed", 1.2, .7), ("gust", 1.8, 1.), ("rain", .3, .2)]:
        reference[variable] = np.maximum(0, reference[variable] + bias + rng.normal(0, noise, len(forecast)))
    output = ROOT / "outputs" / "demo" / "training_synthetic.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    build_dataset(forecast, reference).to_csv(output, index=False)
    print(f"Synthetic training fixture: {output}")


if __name__ == "__main__":
    main()
