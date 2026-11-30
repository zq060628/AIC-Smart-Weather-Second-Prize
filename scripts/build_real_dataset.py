import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data.real_dataset import build_real_dataset


def main():
    parser = argparse.ArgumentParser(description="Build the versioned real forecast/reference dataset")
    parser.add_argument("--config", type=Path, default=Path("config/validation_mvp.yaml"))
    parser.add_argument("--output", type=Path, default=Path("data/processed/paired"))
    args = parser.parse_args()
    _, manifest, quality = build_real_dataset(args.config, args.output)
    mirror = Path("outputs/real/dataset")
    mirror.mkdir(parents=True, exist_ok=True)
    for name in ["dataset_manifest.json", "data_quality_report.json", "split_manifest.csv"]:
        (mirror / name).write_bytes((args.output / name).read_bytes())
    print(json.dumps({
        "dataset_version": manifest["dataset_version"], "rows": manifest["sample_count"],
        "usable_rows": manifest["usable_sample_count"], "split_ranges": manifest["split_ranges"],
        "full_risk_rows": quality["usable_full_risk_rows"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
