import json
from src.data.demo import demo_grid, demo_weather
from src.planner.baselines import compare_routes
from src.utils.config import ROOT, load_config
from src.risk.probabilistic import RiskEvaluator
from src.risk.explainability import explain_route, compare_explanations


def main():
    config = load_config()
    profile = load_config("uav_profiles.yaml")["demo_quad"]
    grid = demo_grid(config["demo"])
    weights = config["risk"]["weights"]
    routes, failures = compare_routes(grid, (2, 2), (22, 22), profile, weights)
    output = ROOT / "outputs" / "demo"
    output.mkdir(parents=True, exist_ok=True)
    explanations = {k: explain_route(grid, r, profile, weights) for k, r in routes.items()}
    report = dict(data_source="synthetic-demo", correction="raw", residual_source="synthetic-calibration",
                  routes=[r.to_dict() for r in routes.values()], failures=failures, explanations=explanations)
    if "shortest" in explanations and "robust" in explanations:
        report["route_change"] = compare_explanations(explanations["shortest"], explanations["robust"])
    (output / "route_comparison.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    geojson = grid.geojson(45, profile, weights)
    surface = RiskEvaluator(grid, profile, weights).surface(45)
    for feature in geojson["features"]:
        p = feature["properties"]
        p.update({key: float(surface[key][p["row"], p["col"]]) for key in ["mean", "std", "probability", "low", "high"]})
    (output / "risk_map.geojson").write_text(json.dumps(geojson), encoding="utf-8")
    demo_weather(config["demo"]).to_csv(output / "demo_weather.csv", index=False)
    print(json.dumps({k: {name: value for name, value in r.to_dict().items() if name != "nodes"} for k, r in routes.items()}, indent=2))
    print(f"Synthetic demo artifacts: {output}")


if __name__ == "__main__":
    main()
