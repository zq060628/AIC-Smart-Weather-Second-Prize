"""Export deterministic API-facing demo cases without changing planner outputs."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api.adapters.core_adapter import plan_mission
from api.schemas import MissionRequest


OUTPUT = ROOT / "outputs/3d_demo/demo_cases"


def compact(result):
    return {
        "mission_id": result["mission_id"],
        "metadata": result["metadata"],
        "start": result["start"],
        "goal": result["goal"],
        "route_divergence": result["route_divergence"],
        "routes": {name: {key: route[key] for key in
                           ["method", "nodes", "coordinates", "path_hash", "distance_m", "expected_risk",
                            "risk_std", "risk_interval", "risk_score_exceedance_frequency", "feasible"]}
                   for name, route in result["routes"].items()},
        "notice": "Route geometry and metrics are direct Python-core outputs.",
    }


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    cases = {
        "real_historical_route_a.json": MissionRequest(mode="REAL_HISTORICAL", altitude_m=80, hour=0),
        "synthetic_route_a.json": MissionRequest(mode="DEMO_SYNTHETIC", altitude_m=100, hour=0),
    }
    for filename, request in cases.items():
        payload = compact(plan_mission(request))
        (OUTPUT / filename).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
