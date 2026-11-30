import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml
from src.data.real_dataset import load_validation_config
from src.data.spatial_features import build_static_features


def main():
    validation_path = ROOT / "config/validation_mvp.yaml"
    local_path = ROOT / "config/local_field_v04.yaml"
    validation = load_validation_config(validation_path)
    with local_path.open(encoding="utf-8") as handle:
        local = yaml.safe_load(handle)
    features, metadata = build_static_features(validation, local)
    output = ROOT / local["static_features"]["output"]
    output.parent.mkdir(parents=True, exist_ok=True)
    features.to_parquet(output, index=False)
    metadata.update({"created_at": datetime.now(timezone.utc).isoformat(),
                     "feature_file": str(output), "feature_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                     "config_sha256": hashlib.sha256(local_path.read_bytes()).hexdigest(),
                     "osm_raw_sha256": {str(path): hashlib.sha256(Path(path).read_bytes()).hexdigest()
                                        for path in metadata["osm_raw_files"]},
                     "elevation_range_m": [float(features.elevation_m.min()), float(features.elevation_m.max())],
                     "building_density_range": [float(features.building_density.min()), float(features.building_density.max())],
                     "roughness_classes": features.landcover_class.value_counts().to_dict(),
                     "limitations": ["OSM building completeness and height tags vary.",
                                     "Building footprint area uses the configured proxy where only an OSM centre was downloaded.",
                                     "Missing building height uses an explicit assumed default.",
                                     "Static features do not constitute observed local wind."]})
    manifest = output.with_name("local_static_features_manifest.json")
    manifest.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
