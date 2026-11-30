import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from src.data.local_field import PhysicsInspiredLocalizer
from src.data.real_dataset import load_validation_config
from src.evaluation.real_backtest import run_localized_scene
from src.models.hybrid_corrector import ValidationGatedHybridCorrector
from src.models.uncertainty import ResidualDistribution
from src.risk.probabilistic import RiskEvaluator
from src.utils.config import load_config
from src.utils.geo import bearing


LABEL = "REAL BACKGROUND + MODEL-ASSISTED LOCALIZATION (NOT LOCAL-WIND TRUTH)"


def _stamp(fig):
    fig.text(.5, .012, LABEL, ha="center", fontsize=8, color="#9a3412", weight="bold")


def _static_figure(features, output):
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), constrained_layout=True)
    panels = [("elevation_m", "DEM elevation (m)", "terrain"),
              ("building_density", "Building-density proxy", "magma"),
              ("roughness_length_m", "Roughness length z0 (m)", "viridis")]
    for ax, (column, title, cmap) in zip(axes, panels):
        field = features.pivot(index="row", columns="col", values=column).to_numpy()
        image = ax.imshow(field, origin="lower", cmap=cmap)
        ax.set(title=title, xlabel="Grid column", ylabel="Grid row")
        fig.colorbar(image, ax=ax, shrink=.8)
    fig.suptitle("V0.4 static spatial inputs | Hangzhou simulated mission area", weight="bold")
    _stamp(fig)
    fig.savefig(output, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _representative_figure(output_dir):
    cases = pd.read_csv(output_dir.parent / "benchmark/cases.csv")
    candidate = cases[(cases.method == "robust") & cases.path_differs_from_shortest].sort_values(
        ["valid_time", "height_m"]).iloc[0]
    valid_time, height = pd.Timestamp(candidate.valid_time), int(candidate.height_m)
    columns = ["time", "information_time", "point_id", "latitude", "longitude", "height_m", "source",
               "source_reference", "wind_speed", "wind_direction", "gust", "rain", "visibility", "temperature",
               "humidity", "wind_speed_reference", "wind_direction_reference", "gust_reference", "rain_reference",
               "visibility_reference", "temperature_reference", "humidity_reference", "pair_usable_full_risk", "split"]
    data = pd.read_parquet(ROOT / "data/processed/paired/real_weather_pairs.parquet", columns=columns,
                           filters=[("split", "=", "test")])
    data.time = pd.to_datetime(data.time, utc=True)
    data.information_time = pd.to_datetime(data.information_time, utc=True)
    model = ValidationGatedHybridCorrector.load(ROOT / "outputs/spatial/models/validation_gated_hybrid.joblib")
    corrected = model.predict(data[data.pair_usable_full_risk])
    snapshot = corrected[(corrected.time == valid_time) & (corrected.height_m == height)]
    config = load_validation_config(ROOT / "config/validation_mvp.yaml")
    profile = load_config("uav_profiles.yaml")[config["uav"]["profile"]]
    residual = ResidualDistribution.load(ROOT / f"outputs/spatial/models/hybrid_residual_h{height}.json")
    localizer = PhysicsInspiredLocalizer.from_files(
        ROOT / "data/processed/spatial/local_static_features.parquet", ROOT / "config/local_field_v04.yaml")
    _, routes, _, grid, _ = run_localized_scene(snapshot, config, profile, residual, localizer)
    start, goal = tuple(config["mission"]["start_point"]["grid"]), tuple(config["mission"]["end_point"]["grid"])
    risk = RiskEvaluator(grid, profile, config["risk"]["weights"], config["risk"]["critical"]).surface(
        bearing(start, goal))["mean"]
    fig, ax = plt.subplots(figsize=(7.2, 6.4), constrained_layout=True)
    image = ax.imshow(risk, origin="lower", cmap="YlOrRd", vmin=0, vmax=max(.25, float(risk.max())))
    colors = {"shortest": "#475569", "weather": "#16a34a", "robust": "#0284c7"}
    for method in ["shortest", "weather", "robust"]:
        route = routes[method]
        ax.plot([node[1] for node in route.nodes], [node[0] for node in route.nodes],
                label=method.title(), color=colors[method], linewidth=2.5,
                linestyle="--" if method == "shortest" else "-")
    ax.scatter([start[1], goal[1]], [start[0], goal[0]], c=["black", "white"], edgecolors="black", s=60, zorder=5)
    ax.set(title=f"First chronological differentiated Robust scene\n{valid_time:%Y-%m-%d %H:%M UTC}, {height} m",
           xlabel="Grid column", ylabel="Grid row")
    ax.legend(loc="upper left")
    fig.colorbar(image, ax=ax, label="Forecast-side expected risk score")
    _stamp(fig)
    fig.savefig(output_dir / "FigV04_02_route_differentiation.png", dpi=220, bbox_inches="tight")
    plt.close(fig)
    return {"scene_id": candidate.scene_id, "selection_rule": "first chronological scene where Robust differs from Shortest"}


def _benchmark_figure(output_dir):
    paired = pd.read_csv(output_dir.parent / "benchmark/paired_comparison.csv")
    summary = pd.read_csv(output_dir.parent / "benchmark/paired_summary.csv").set_index("method")
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5), constrained_layout=True)
    methods = ["weather", "robust"]
    axes[0].bar(methods, 100 * summary.loc[methods, "differentiated_path_rate"], color=["#16a34a", "#0284c7"])
    axes[0].set(title="Path differentiation", ylabel="Scenes differing from Shortest (%)", ylim=(0, 100))
    axes[1].boxplot([paired[paired.method == method].risk_reduction_pct for method in methods], tick_labels=methods,
                    showfliers=False)
    axes[1].axhline(0, color="#64748b", linewidth=1)
    axes[1].set(title="Paired reference-risk score change", ylabel="Reduction vs Shortest (%)")
    for method, color in zip(methods, ["#16a34a", "#0284c7"]):
        group = paired[paired.method == method]
        axes[2].scatter(group.distance_increase_pct, group.risk_reduction_pct, s=18, alpha=.55,
                        label=method, color=color)
    axes[2].axhline(0, color="#64748b", linewidth=1)
    axes[2].set(title="Per-scene trade-off", xlabel="Distance increase (%)", ylabel="Risk-score reduction (%)")
    axes[2].legend()
    fig.suptitle("V0.4 30-day paired backtest | 120 scenes | UTC-date block bootstrap", weight="bold")
    _stamp(fig)
    fig.savefig(output_dir / "FigV04_03_30day_spatial_backtest.png", dpi=220, bbox_inches="tight")
    plt.close(fig)


def main():
    output = ROOT / "outputs/spatial/figures"
    output.mkdir(parents=True, exist_ok=True)
    features = pd.read_parquet(ROOT / "data/processed/spatial/local_static_features.parquet")
    _static_figure(features, output / "FigV04_01_static_spatial_features.png")
    representative = _representative_figure(output)
    _benchmark_figure(output)
    manifest = {"label": LABEL, "figures": sorted(path.name for path in output.glob("*.png")),
                "representative": representative,
                "prohibited_claim": "Figures do not validate independent high-resolution local wind or real flight safety benefit."}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
