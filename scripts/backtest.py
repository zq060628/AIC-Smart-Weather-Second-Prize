import argparse
import json
import platform
import time
from pathlib import Path
from importlib.metadata import version
import pandas as pd

from src.evaluation.backtest import backtest_case, aggregate_results
from src.evaluation.scenarios import synthetic_case, EVENTS
from src.utils.config import ROOT, load_config
from src.evaluation.dataset import read_spatial_csv, snapshot_grid
from src.models.uncertainty import ResidualDistribution
from src.models.weather_corrector import WeatherCorrector


def run_synthetic(stage="mvp", days=None, output=None):
    config, bench = load_config(), load_config("benchmark.yaml")
    stage_config = bench["stages"][stage]
    days = stage_config["days"] if days is None else days
    if days < 1:
        raise ValueError("天数必须大于 0")
    output = Path(output or ROOT / "outputs" / "benchmark")
    output.mkdir(parents=True, exist_ok=True)
    profile = load_config("uav_profiles.yaml")["demo_quad"]
    scenario_config = dict(config["demo"], grid_size=bench["grid_size"], cell_size_m=bench["cell_size_m"])
    rows, paths = [], []
    started = time.perf_counter()
    for day in range(days):
        for height in bench["heights_m"]:
            forecast, reference, event = synthetic_case(scenario_config, height, day, bench["seed"])
            decision_time = pd.Timestamp(bench["start_time"]) + pd.Timedelta(days=day)
            forecast.residual_model.assert_available(decision_time, correction="raw")
            for route_id in stage_config["routes"]:
                task = bench["routes"][route_id]
                records, routes = backtest_case(forecast, reference, tuple(task["start"]), tuple(task["goal"]),
                        profile, config["risk"]["weights"], config["risk"]["critical"], bench["unsafe_threshold"],
                        risk_weight=config["planner"]["risk_weight"], uncertainty_weight=config["planner"]["uncertainty_weight"],
                        energy_weight=config["planner"]["energy_weight"])
                identity = dict(day=day, decision_time=str(decision_time), height_m=height, route=route_id, event=event)
                rows.extend(dict(**identity, **record) for record in records)
                paths.append(dict(**identity, routes={k: r.nodes for k, r in routes.items()}))
        if (day + 1) % 5 == 0:
            print(f"Completed {day + 1}/{days} synthetic days", flush=True)
    frame = pd.DataFrame(rows)
    frame.to_csv(output / "cases.csv", index=False)
    summary = aggregate_results(frame)
    (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    pd.DataFrame(summary).to_csv(output / "summary.csv", index=False)
    (output / "routes.json").write_text(json.dumps(paths, ensure_ascii=False), encoding="utf-8")
    manifest = dict(source="synthetic-only", correction="raw", residual_source="synthetic-calibration", stage=stage,
                    days=days, routes=stage_config["routes"], heights_m=bench["heights_m"], cases=len(paths), method_rows=len(rows),
                    events=frame.event.value_counts().to_dict(), city=bench["city"], departures_per_day=1,
                    parameters=dict(risk=config["risk"], planner=config["planner"], uncertainty=config["uncertainty"],
                                    profile=profile, geometry=scenario_config),
                    start_time=bench["start_time"], forecast_issued_at="synthetic decision time; no real forecast vintage",
                    reference="independent synthetic realization; never passed to optimizer", seed=bench["seed"],
                    unsafe_threshold=bench["unsafe_threshold"], critical=config["risk"]["critical"],
                    environment=dict(python=platform.python_version(), **{p: version(p) for p in ["numpy", "pandas", "lightgbm"]}),
                    duration_s=round(time.perf_counter() - started, 2),
                    limitations=["每日一个 UTC 起飞快照", "合成参考并非真实观测", "未按航段到达时间查询天气", "未证明实际飞行事故概率或跨区域泛化"])
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def run_csv(forecast_path, reference_path, residual_path, output, model_path=None):
    import hashlib
    config, bench = load_config(), load_config("benchmark.yaml")
    forecast = read_spatial_csv(forecast_path, forecast=True)
    reference = read_spatial_csv(reference_path)
    if set(forecast.source) & set(reference.source):
        raise ValueError("预报与参考来源不能相同")
    if forecast[["time", "height_m"]].drop_duplicates().sort_values(["time", "height_m"]).reset_index(drop=True).equals(
            reference[["time", "height_m"]].drop_duplicates().sort_values(["time", "height_m"]).reset_index(drop=True)) is False:
        raise ValueError("预报与参考时间/高度快照不完整匹配")
    residual = ResidualDistribution.load(residual_path)
    correction = "raw"
    if model_path:
        model = WeatherCorrector.load(model_path)
        correction = model.kind
        trained_until = model.metadata.get("training_end")
        if not trained_until or pd.Timestamp(trained_until) >= forecast.issued_at.min():
            raise ValueError("模型训练时间不得覆盖回测决策时间")
        forecast = model.predict(forecast)
    geometry = dict(config["demo"], grid_size=bench["grid_size"], cell_size_m=bench["cell_size_m"])
    profile = load_config("uav_profiles.yaml")["demo_quad"]
    rows, paths = [], []
    for (valid_time, height), snapshot in forecast.groupby(["time", "height_m"]):
        if snapshot.issued_at.nunique() != 1:
            raise ValueError("同一网格快照必须来自同一起报时刻")
        decision_time = snapshot.issued_at.iloc[0]
        residual.assert_available(decision_time, correction)
        observed = reference[(reference.time == valid_time) & (reference.height_m == height)]
        planning_grid = snapshot_grid(snapshot, geometry, residual)
        reference_grid = snapshot_grid(observed, geometry)
        for route_id, task in bench["routes"].items():
            records, routes = backtest_case(planning_grid, reference_grid, tuple(task["start"]), tuple(task["goal"]),
                        profile, config["risk"]["weights"], config["risk"]["critical"], bench["unsafe_threshold"],
                        risk_weight=config["planner"]["risk_weight"], uncertainty_weight=config["planner"]["uncertainty_weight"],
                        energy_weight=config["planner"]["energy_weight"])
            identity = dict(time=str(valid_time), decision_time=str(decision_time), height_m=float(height), route=route_id)
            rows.extend(dict(**identity, **record) for record in records)
            paths.append(dict(**identity, routes={k: r.nodes for k, r in routes.items()}))
    output = Path(output or ROOT / "outputs" / "benchmark_csv")
    output.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(rows)
    frame.to_csv(output / "cases.csv", index=False)
    summary = aggregate_results(frame)
    pd.DataFrame(summary).to_csv(output / "summary.csv", index=False)
    (output / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8")
    (output / "routes.json").write_text(json.dumps(paths), encoding="utf-8")
    manifest = dict(source="user-supplied-spatial-csv", forecast_sources=list(forecast.source.unique()),
                    reference_sources=list(reference.source.unique()), correction=correction, cases=len(paths),
                    method_rows=len(rows), residual_metadata=residual.metadata,
                    python=platform.python_version(),
                    hashes={str(p): hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in [forecast_path, reference_path, residual_path]},
                    limitations=["检查来源标记与时间边界，真实独立性仍需数据提供者验证", "起飞时刻静态快照"])
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description="独立合成参考天气回测；不下载或冒充90天真实观测")
    parser.add_argument("--stage", choices=["mvp", "extended"], default="mvp")
    parser.add_argument("--days", type=int)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--forecast", type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--residuals", type=Path)
    parser.add_argument("--model", type=Path, help="仅加载可信本地 joblib 模型")
    args = parser.parse_args()
    if any([args.forecast, args.reference, args.residuals, args.model]):
        if not all([args.forecast, args.reference, args.residuals]):
            parser.error("CSV 回测必须同时指定 --forecast --reference --residuals")
        result = run_csv(args.forecast, args.reference, args.residuals, args.output, args.model)
    else:
        result = run_synthetic(args.stage, args.days, args.output)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
