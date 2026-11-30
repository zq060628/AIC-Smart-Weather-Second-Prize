from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load_config(name="config.yaml"):
    with (ROOT / "config" / name).open(encoding="utf-8") as file:
        return yaml.safe_load(file)
