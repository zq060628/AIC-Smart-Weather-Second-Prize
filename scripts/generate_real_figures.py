from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src.data.real_dataset import load_validation_config
from src.evaluation.real_backtest import run_scene
from src.models.uncertainty import ResidualDistribution
from src.models.weather_corrector import WeatherCorrector
from src.risk.explainability import explain_route
from src.risk.probabilistic import RiskEvaluator
from src.utils.config import load_config


FIGURES = ROOT / "outputs/real/benchmark/figures"
DEMO = ROOT / "outputs/real/demo"


def _save(fig, name):
    fig.tight_layout()
    fig.savefig(FIGURES / name, dpi=180, bbox_inches="tight")
    plt.close(fig)


def _representative():
    cases = pd.read_csv(ROOT / "outputs/real/benchmark/cases.csv")
    row = cases[cases.method == "shortest"].sort_values("mean_reference_risk", ascending=False).iloc[0]
    columns = ["time", "information_time", "point_id", "latitude", "longitude", "height_m", "source",
               "source_reference", "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature",
               "humidity", "wind_speed_reference", "wind_direction_reference", "gust_reference", "rain_reference",
               "visibility_reference", "temperature_reference", "humidity_reference", "pair_usable_full_risk", "split"]
    data = pd.read_parquet(ROOT / "data/processed/paired/real_weather_pairs.parquet", columns=columns,
                           filters=[("split", "=", "test")])
    data.time = pd.to_datetime(data.time, utc=True)
    data.information_time = pd.to_datetime(data.information_time, utc=True)
    valid_time = pd.Timestamp(row.valid_time)
    snapshot = data[(data.time == valid_time) & (data.height_m == row.height_m)]
    model = WeatherCorrector.load(ROOT / "outputs/real/models/models/weather_corrector_selected.joblib")
    model_manifest = json.loads((ROOT / "outputs/real/models/manifest.json").read_text(encoding="utf-8"))
    residual = ResidualDistribution.load(
        ROOT / "outputs/real/models" / model_manifest["uncertainty"]["altitude_banks"][str(int(row.height_m))])
    config = load_validation_config(ROOT / "config/validation_mvp.yaml")
    profile = load_config("uav_profiles.yaml")[config["uav"]["profile"]]
    corrected = model.predict(snapshot)
    records, routes, path_hash, forecast_grid, reference_grid = run_scene(corrected, config, profile, residual)
    return row, records, routes, path_hash, forecast_grid, reference_grid, config, profile


def generate():
    FIGURES.mkdir(parents=True, exist_ok=True)
    DEMO.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(12, 3.2))
    ax.axis("off")
    labels = ["Historical forecast\nfixed +24 h", "Train-only\nweather correction", "Validation-only\nresidual bootstrap",
              "Forecast-side\nroute planning", "Freeze path", "ERA5 + METAR\npost-event evaluation"]
    colors = ["#2563eb", "#0ea5e9", "#14b8a6", "#22c55e", "#f59e0b", "#ef4444"]
    for i, (label, color) in enumerate(zip(labels, colors)):
        x = .02 + i * .163
        ax.add_patch(plt.Rectangle((x, .35), .135, .3, color=color, alpha=.88, transform=ax.transAxes))
        ax.text(x + .0675, .5, label, ha="center", va="center", color="white", fontsize=9, transform=ax.transAxes)
        if i < len(labels) - 1:
            ax.annotate("", xy=(x + .16, .5), xytext=(x + .137, .5), xycoords=ax.transAxes,
                        arrowprops=dict(arrowstyle="->", lw=1.8, color="#334155"))
    ax.set_title("REAL-DATA MVP | Information available at decision time remains isolated from reference weather", fontsize=13)
    _save(fig, "Fig01_system_pipeline.png")

    comparison = pd.read_csv(ROOT / "outputs/real/models/model_comparison.csv")
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    for ax, target in zip(axes, ["wind_speed", "gust", "rain"]):
        values = comparison.set_index("model")[f"test_{target}_mae"].sort_values()
        ax.barh(values.index, values.values, color="#2563eb")
        ax.set_title(f"{target} Test MAE")
        ax.set_xlabel("MAE")
    fig.suptitle("REAL | Forecast correction comparison (Test was not used for model selection)")
    _save(fig, "Fig02_forecast_correction_comparison.png")

    coverage = pd.read_csv(ROOT / "outputs/real/models/uncertainty_calibration.csv")
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.plot([.75, 1], [.75, 1], "--", color="#64748b", label="ideal")
    for variable, group in coverage.groupby("variable"):
        ax.plot(group.nominal_coverage, group.empirical_test_coverage, marker="o", label=variable)
    ax.set(xlabel="Nominal interval", ylabel="Empirical Test coverage", xlim=(.78, .97), ylim=(.75, 1.0))
    ax.legend()
    ax.set_title("REAL | Validation-calibrated empirical residual intervals")
    _save(fig, "Fig03_uncertainty_calibration.png")

    row, records, routes, path_hash, forecast_grid, reference_grid, config, profile = _representative()
    evaluator = RiskEvaluator(forecast_grid, profile, config["risk"]["weights"], config["risk"]["critical"])
    risk = evaluator.surface(45)["mean"]
    fig, ax = plt.subplots(figsize=(6, 5))
    image = ax.imshow(risk, origin="lower", cmap="RdYlGn_r", vmin=0, vmax=max(.4, risk.max()))
    fig.colorbar(image, ax=ax, label="Expected risk score")
    ax.set_title(f"REAL | Forecast-side risk map\n{row.valid_time}, {int(row.height_m)} m")
    ax.set(xlabel="Grid column (east)", ylabel="Grid row (north)")
    _save(fig, "Fig04_weather_risk_map.png")

    fig, ax = plt.subplots(figsize=(6, 5))
    ax.imshow(risk, origin="lower", cmap="Greys", alpha=.35)
    colors = {"direct": "#a855f7", "shortest": "#64748b", "weather": "#16a34a", "robust": "#0284c7"}
    for method, route in routes.items():
        ax.plot([p[1] for p in route.nodes], [p[0] for p in route.nodes], lw=2.5, label=method, color=colors[method])
    ax.legend()
    ax.set_title("REAL | Frozen route comparison (representative case)")
    ax.set(xlabel="Grid column", ylabel="Grid row")
    _save(fig, "Fig05_route_comparison.png")

    fig, ax = plt.subplots(figsize=(8, 4))
    for method in ["shortest", "weather", "robust"]:
        route = routes[method]
        values = []
        for i, node in enumerate(route.nodes):
            if len(route.nodes) == 1:
                heading = 0
            else:
                from src.utils.geo import bearing
                heading = bearing(route.nodes[max(0, i - 1)], route.nodes[min(len(route.nodes) - 1, i + 1)])
            values.append(RiskEvaluator(reference_grid, profile, config["risk"]["weights"]).node(node, heading)["point"])
        ax.plot(np.linspace(0, route.distance_m / 1000, len(values)), values, label=method)
    ax.axhline(config["risk"]["threshold"], ls="--", color="#dc2626", label="score threshold")
    ax.legend()
    ax.set(xlabel="Distance along route (km)", ylabel="Reference risk score",
           title="REAL | Route risk profile under post-event reference")
    _save(fig, "Fig06_route_risk_profile.png")

    before = explain_route(forecast_grid, routes["shortest"], profile, config["risk"]["weights"])["contributions"]
    after = explain_route(forecast_grid, routes["robust"], profile, config["risk"]["weights"])["contributions"]
    names = list(before)
    x = np.arange(len(names))
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(x - .18, [before[k] for k in names], .36, label="Shortest")
    ax.bar(x + .18, [after[k] for k in names], .36, label="Robust")
    ax.set_xticks(x, names)
    ax.legend()
    ax.set_ylabel("Contribution to expected risk score")
    ax.set_title("REAL | Flight-risk contribution decomposition (not causal / not SHAP)")
    _save(fig, "Fig07_risk_contribution_before_after.png")

    summary = pd.read_csv(ROOT / "outputs/real/benchmark/summary.csv")
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    axes[0].bar(summary.method, summary.mean_reference_risk_mean, color="#0ea5e9")
    axes[0].set(title="Mean post-event reference risk", ylabel="Risk score")
    axes[1].bar(summary.method, summary.feasibility_rate, color="#22c55e")
    axes[1].set(title="Feasibility rate", ylim=(0, 1.05))
    for ax in axes:
        ax.tick_params(axis="x", rotation=25)
    fig.suptitle("REAL | 30-day backtest, 120 paired scenes")
    _save(fig, "Fig08_30day_backtest_summary.png")

    scene_id = row.scene_id
    all_routes = json.loads((ROOT / "outputs/real/benchmark/routes.geojson").read_text(encoding="utf-8"))
    selected_features = [f for f in all_routes["features"] if f["properties"]["scene_id"] == scene_id]
    (DEMO / "route_comparison.geojson").write_text(json.dumps(
        {"type": "FeatureCollection", "features": selected_features}, ensure_ascii=False), encoding="utf-8")
    (DEMO / "representative_case.json").write_text(json.dumps({
        "data_label": "REAL_HISTORICAL", "scene_id": scene_id, "valid_time": row.valid_time,
        "height_m": int(row.height_m), "planned_path_hash": path_hash, "records": records,
        "note": "Simulated mission endpoints; ERA5/METAR post-event reference; no real flight claim.",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return [path.name for path in sorted(FIGURES.glob("*.png"))]


if __name__ == "__main__":
    print(json.dumps(generate(), ensure_ascii=False, indent=2))
