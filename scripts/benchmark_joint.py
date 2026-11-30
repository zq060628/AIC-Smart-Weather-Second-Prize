"""Frozen 30-day paired evaluation of a fixed task vs joint altitude/time search."""
from pathlib import Path
import sys,json,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
from api.adapters.core_adapter import _real_grid,real_test_data
from src.planner.mission_optimizer import optimize_candidates
from src.planner.astar import astar,NoRouteError
from src.data.real_dataset import load_validation_config
from src.evaluation.real_backtest import snapshot_to_grid
from src.evaluation.backtest import evaluate_reference
from src.evaluation.statistics import block_bootstrap_mean
from src.utils.config import load_config


def run():
    out=ROOT/'outputs/joint';out.mkdir(exist_ok=True)
    cfg=load_config();validation=load_validation_config(ROOT/'config/validation_mvp.yaml')
    profile=load_config('uav_profiles.yaml')['demo_quad'];weights=cfg['risk']['weights']
    data=pd.read_parquet(ROOT/'data/processed/paired/real_weather_pairs.parquet',filters=[('split','=','test')])
    data.time=pd.to_datetime(data.time,utc=True)
    origin=data.time.min();times=sorted(data.loc[data.time.dt.hour==6,'time'].unique())[:30]
    records=[];candidates=[];start,goal=(2,2),(18,18);begin=time.perf_counter()
    for i,t in enumerate(times):
        hour=int((pd.Timestamp(t)-origin)/pd.Timedelta(hours=1))
        result=optimize_candidates(lambda alt,h:_real_grid(alt,h,optimized=True),start,goal,profile,weights,t,
            range(hour,hour+6),delay_penalty=.02,uncertainty_weight=1.)
        candidates.extend(dict(date=str(pd.Timestamp(t).date()),**row) for row in result['candidates'])
        best=result['best']
        for policy,alt,h,optimized,hard in [('raw_fixed80',80,hour,False,False),
                                          ('raw_fixed60',60,hour,False,False),
                                          ('optimized_fixed60',60,hour,True,True),
                                          ('optimized_fixed80',80,hour,True,True),
                                          ('joint',best['altitude_m'] if best else 80,best['hour'] if best else hour,True,True)]:
            row=dict(date=str(pd.Timestamp(t).date()),policy=policy,altitude_m=alt,delay_hours=h-hour,
                     planned=False,reference_available=False)
            if policy=='joint' and best is None: records.append(row);continue
            grid=_real_grid(alt,h,optimized=optimized)
            try: route=astar(grid,start,goal,profile,weights,mode='robust',enforce_physical_limits=hard)
            except NoRouteError: records.append(row);continue
            row.update(planned=True,expected_risk=route.expected_risk,distance_m=route.distance_m,energy_wh=route.energy_wh)
            # Reference is loaded into evaluator only after candidate selection and route freeze.
            snapshot=data[(data.time==grid.valid_time)&(data.height_m==alt)]
            if snapshot.pair_usable_full_risk.all() and len(snapshot)==9:
                measured=evaluate_reference(snapshot_to_grid(snapshot,validation,reference=True),route,profile,weights)
                row.update(reference_available=True,reference_risk=measured['reference_mean_risk'],
                           reference_physical_violation=measured['physical_limit_fraction']>0)
            records.append(row)
        print(f'{i+1}/30 days',flush=True)
    frame=pd.DataFrame(records);frame.to_csv(out/'cases.csv',index=False)
    pd.DataFrame(candidates).to_csv(out/'candidates.csv',index=False)
    base=frame[frame.policy=='raw_fixed80'].set_index('date');joint=frame[frame.policy=='joint'].set_index('date')
    paired=base[['reference_risk']].join(joint[['reference_risk']],lsuffix='_baseline',rsuffix='_joint').dropna().reset_index()
    paired['risk_reduction_pct']=100*(1-paired.reference_risk_joint/paired.reference_risk_baseline)
    paired.to_csv(out/'paired.csv',index=False)
    comparisons=[]
    import numpy as np
    for baseline_policy in ['raw_fixed80','raw_fixed60','optimized_fixed80','optimized_fixed60']:
        baseline=frame[frame.policy==baseline_policy].set_index('date')
        matched=baseline[['reference_risk']].join(joint[['reference_risk']],lsuffix='_baseline',rsuffix='_joint').dropna().reset_index()
        matched['risk_reduction_pct']=100*(1-matched.reference_risk_joint/matched.reference_risk_baseline)
        matched['baseline_policy']=baseline_policy
        matched.to_csv(out/f'paired_{baseline_policy}.csv',index=False)
        values=matched.risk_reduction_pct.to_numpy();rng=np.random.default_rng(2026)
        if len(values):
            starts=rng.integers(0,len(values),(2000,int(np.ceil(len(values)/7))))
            indices=((starts[...,None]+np.arange(7))%len(values)).reshape(2000,-1)[:,:len(values)]
            interval=np.quantile(values[indices].mean(axis=1),[.025,.975]).tolist()
        else: interval=[None,None]
        comparisons.append(dict(baseline=baseline_policy,paired_n=len(values),
            mean_reduction_pct=float(values.mean()) if len(values) else None,ci95_7day=interval))
    summary=[]
    for policy,g in frame.groupby('policy'):
        evaluated=g[g.reference_available]
        summary.append(dict(policy=policy,n=len(g),planned=int(g.planned.sum()),evaluated=len(evaluated),
            reference_violation_count=int(evaluated.reference_physical_violation.eq(True).sum()),
            mean_reference_risk=float(evaluated.reference_risk.mean()),
            mean_delay_hours=float(g[g.planned].delay_hours.mean()),altitude_counts=g[g.planned].altitude_m.value_counts().to_dict()))
    manifest=dict(version='joint_v1',scope='post-review comparison; same 30 dates; simulated task endpoints',
        decision_time='earliest candidate departure; all candidate information_time <= cutoff',
        delay_penalty=.02,uncertainty_weight=1.,parameter_search=False,summary=summary,
        paired_risk_reduction=block_bootstrap_mean(paired,'risk_reduction_pct','date'),comparisons=comparisons,
        elapsed_seconds=time.perf_counter()-begin)
    (out/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(manifest,ensure_ascii=False,indent=2))

if __name__=='__main__':run()
