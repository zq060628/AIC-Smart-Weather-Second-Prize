"""Four-policy ablation on the original 30-day schedule. No parameter search."""
from pathlib import Path
import sys,json,time,hashlib
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import pandas as pd
from src.data.real_dataset import load_validation_config
from src.evaluation.real_backtest import snapshot_to_grid,hash_routes
from src.evaluation.backtest import evaluate_reference
from src.planner.baselines import compare_routes
from src.models.replay_service import hybrid_replay_artifacts,hybrid_replay_forecast
from src.models.uncertainty import ResidualDistribution
from src.utils.config import load_config


def run():
    out=ROOT/'outputs/optimized';out.mkdir(exist_ok=True)
    config=load_validation_config(ROOT/'config/validation_mvp.yaml')
    profile=load_config('uav_profiles.yaml')['demo_quad'];weights=config['risk']['weights']
    dataset=ROOT/'data/processed/paired/real_weather_pairs.parquet'
    fields=['time','information_time','point_id','latitude','longitude','height_m','source','source_reference',
            'wind_speed','wind_direction','gust','rain','visibility','temperature','humidity',
            'wind_speed_reference','wind_direction_reference','gust_reference','rain_reference','visibility_reference',
            'temperature_reference','humidity_reference','pair_usable_full_risk']
    raw=pd.read_parquet(dataset,columns=fields,filters=[('split','=','test')])
    raw.time=pd.to_datetime(raw.time,utc=True)
    hybrid=hybrid_replay_forecast()
    hmodel,hbanks,_=hybrid_replay_artifacts()
    rbanks={h:ResidualDistribution.load(ROOT/f'outputs/real/models/real_residual_distribution_h{h}.json') for h in [60,80,100,120]}
    times=sorted(raw.loc[raw.time.dt.hour==6,'time'].unique())[:30]
    start,goal=(2,2),(18,18)
    records=[];t0=time.perf_counter()
    for i,t in enumerate(times):
        for height in [60,80,100,120]:
            snapshot=raw[(raw.time==t)&(raw.height_m==height)]
            if len(snapshot)!=9 or not snapshot.pair_usable_full_risk.all():
                raise ValueError('Evaluation snapshot incomplete; do not silently skip')
            reference=snapshot_to_grid(snapshot,config,reference=True)
            learned=hybrid[(hybrid.time==t)&(hybrid.height_m==height)]
            for name,predicted,bank,hard in [
                ('raw_original',snapshot,rbanks[height],False),
                ('raw_hard',snapshot,rbanks[height],True),
                ('hybrid_only',learned,hbanks[height],False),
                ('hybrid_hard',learned,hbanks[height],True)]:
                grid=snapshot_to_grid(predicted,config,residual=bank)
                decision_time=pd.Timestamp(predicted.information_time.iloc[0])
                bank.assert_available(decision_time,'raw' if name.startswith('raw') else hmodel.kind)
                tick=time.perf_counter()
                routes,failures=compare_routes(grid,start,goal,profile,weights,critical=.85,
                    risk_weight=6,uncertainty_weight=4,energy_weight=.3,enforce_physical_limits=hard)
                latency=time.perf_counter()-tick
                for method in ['direct','shortest','weather','robust']:
                    route=routes.get(method);admissible=route is not None and route.feasible
                    row=dict(date=str(pd.Timestamp(t).date()),height=height,policy=name,method=method,
                        admissible=admissible,planner_seconds=latency,failure=failures.get(method,''),
                        path_hash=hash_routes({method:route}) if route else '',reference_physical_violation=None)
                    if route:
                        measured=evaluate_reference(reference,route,profile,weights)
                        row.update(reference_physical_violation=measured['physical_limit_fraction']>0,
                            reference_risk=measured['reference_mean_risk'],distance_m=route.distance_m,
                            forecast_expected_risk=route.expected_risk)
                    records.append(row)
        print(f'{i+1}/30 dates',flush=True)
    frame=pd.DataFrame(records);frame.to_csv(out/'cases.csv',index=False)
    summaries=[]
    for (policy,method),group in frame.groupby(['policy','method']):
        allowed=group[group.admissible]
        violated=int(allowed.reference_physical_violation.eq(True).sum())
        summaries.append(dict(policy=policy,method=method,n=len(group),admissible=int(group.admissible.sum()),
            rejected=int((~group.admissible).sum()),admissible_reference_violations=violated,
            violation_rate_among_admissible=violated/len(allowed) if len(allowed) else None,
            mean_reference_risk_admissible=float(allowed.reference_risk.mean()) if len(allowed) else None,
            planner_median_seconds=float(group.planner_seconds.median())))
    summary=pd.DataFrame(summaries);summary.to_csv(out/'summary.csv',index=False)
    manifest=dict(version='optimized_v1',dataset_sha256=hashlib.sha256(dataset.read_bytes()).hexdigest(),
        scenarios=120,policy_method_records=len(frame),elapsed_seconds=time.perf_counter()-t0,
        parameter_search=False,reference_used_for_planning=False,
        evaluation_status='post-review ablation on previously inspected Test; not a new holdout',
        limitation='admissible means declared forecast envelope only; visibility is assumed and UAV limits uncalibrated',
        metrics_note='rejection counts must accompany violation rates to expose coverage tradeoffs')
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(summary.to_string(index=False))


if __name__=='__main__':run()
