"""Frozen development comparison: empirical budget vs weighted routing.

Forecast-only planning, then separate ERA5/METAR reference evaluation. This is a
development replay of existing dates, not an unseen-period validation claim.
"""
from pathlib import Path
import sys,json,time,hashlib
from dataclasses import replace
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from api.adapters.core_adapter import build_grid,configs,real_test_data
from api.adapters.budget_service import weather_engine
from api.schemas import MissionRequest
from src.planner.astar import astar,NoRouteError
from src.planner.risk_budget import ScenarioWeather,BudgetOptions,budget_route,stable_update
from src.models.uncertainty import ResidualDistribution
from src.evaluation.real_backtest import snapshot_to_grid
from src.data.demo import demo_grid
from src.planner.grid import WeatherGrid


def run():
    output=ROOT/'outputs/budget';output.mkdir(exist_ok=True)
    hours=[0,6,12,18,24,30,36,42,86,240,420]
    policies=['weighted','budget_05','budget_10','budget_20','budget_10_static']
    sources=['src/planner/risk_budget.py','api/adapters/budget_service.py','src/models/scenario_calibration.py','outputs/budget/models/conditional_scenarios.joblib']
    protocol=dict(scope='development replay; previously inspected historical dates',hours=hours,policies=policies,
        altitude_m=80,spatial_weather=True,profile='demo_quad',reference='ERA5/METAR regional reference, no shared terrain correction',
        source_hashes={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in sources})
    (output/'protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    cfg,profiles,validation=configs();profile=profiles['demo_quad'];weights=cfg['risk']['weights']
    data=pd.read_parquet(ROOT/'data/processed/paired/real_weather_pairs.parquet',filters=[('split','=','test')])
    data.time=pd.to_datetime(data.time,utc=True);first=real_test_data().time.min()
    rows=[]
    for hour in hours:
        req=MissionRequest(hour=hour,spatial_weather=True,budget_enabled=True)
        grid=build_grid(req.mode,80,hour,optimized=True,spatial_weather=True)
        def reference_frame(offset):
            snapshot=data[data.time.eq(first+pd.Timedelta(hours=hour+offset)) & data.height_m.eq(80)]
            ref=snapshot_to_grid(snapshot,validation,reference=True)
            ref.residual_model=ResidualDistribution(['gust'],np.zeros((32,1)))
            return ref
        reference=ScenarioWeather(reference_frame(0),profile,weights,BudgetOptions(samples=32,max_duration_s=7200,max_energy_wh=2000),reference_frame)
        for policy in policies:
            start=time.monotonic();record=dict(hour=hour,policy=policy,feasible=False)
            try:
                budget=.05 if policy=='budget_05' else .20 if policy=='budget_20' else .10
                request=req.model_copy(update={'risk_budget':budget,'time_aware':policy!='budget_10_static'})
                engine=weather_engine(request,grid,profile,weights)
                route=astar(grid,(2,2),(18,18),profile,weights,mode='robust',enforce_physical_limits=True) if policy=='weighted' else budget_route(engine,(2,2),(18,18))
                measured=engine.evaluate(route.nodes)
                truth=reference.evaluate(route.nodes)
                record.update(feasible=True,scenario_exceedance=measured.budget_report['scenario_exceedance'],budget=budget,
                    satisfies_budget=measured.feasible,reference_exceeded=not truth.budget_report['nominal_thresholds_passed'],
                    distance_m=measured.distance_m,duration_s=measured.duration_s,energy_wh=measured.energy_wh,
                    turns=measured.budget_report['turn_count'],reference_risk=truth.expected_risk)
            except (NoRouteError,ValueError) as exc:record['reason']=str(exc)
            record['seconds']=time.monotonic()-start;rows.append(record)
        print(f'hour {hour} complete',flush=True)
    frame=pd.DataFrame(rows);frame.to_csv(output/'cases.csv',index=False,encoding='utf-8-sig')
    available=frame[frame.feasible].copy()
    available['probability_bin']=pd.cut(available.scenario_exceedance,[0,.05,.1,.2,.5,1],include_lowest=True).astype(str)
    available.groupby(['policy','probability_bin']).agg(cases=('hour','count'),predicted_mean=('scenario_exceedance','mean'),
        reference_exceedance_rate=('reference_exceeded','mean')).reset_index().to_csv(output/'reference_calibration.csv',index=False,encoding='utf-8-sig')
    summary=[]
    for policy,group in frame.groupby('policy',sort=False):
        feasible=group[group.feasible]
        summary.append(dict(policy=policy,cases=len(group),planned=len(feasible),
            budget_violations=int((~feasible.satisfies_budget.astype(bool)).sum()),
            reference_exceeded=int(feasible.reference_exceeded.sum()),
            mean_duration_s=float(feasible.duration_s.mean()) if len(feasible) else None,
            median_runtime_s=float(group.seconds.median())))
    # A separate synthetic weather-update sequence, with both policies starting
    # from the same task. Count adopted geometry changes, not solver invocations.
    base=demo_grid(cfg['demo'],80,0);storm=demo_grid(cfg['demo'],80,0,True)
    opts=BudgetOptions(samples=128,time_aware=False,budget=.15,max_expansions=3000)
    seed=budget_route(ScenarioWeather(base,profile,weights,opts),(2,2),(22,22))
    active={'always':seed,'stable':seed};events=[]
    for strength in [0.,.03,.08,.25,.08,0.]:
        g=WeatherGrid({k:(1-strength)*v+strength*storm.fields[k] for k,v in base.fields.items()},base.cell_size_m,base.latitude,base.longitude,
                      blocked=base.blocked,residual_model=base.residual_model,uncertainty_scale=(1-strength)*base.uncertainty_scale+strength*storm.uncertainty_scale)
        for policy in ['always','stable']:
            engine=ScenarioWeather(g,profile,weights,opts);old=active[policy]
            try:
                if policy=='stable':new,decision=stable_update(engine,old.nodes);action=decision['action']
                else:new=budget_route(engine,old.nodes[0],old.nodes[-1]);action='recompute'
                changed=new is not None and new.nodes!=old.nodes
                events.append(dict(strength=strength,policy=policy,action=action,changed=changed,feasible=new is not None,
                                   scenario_exceedance=new.budget_report['scenario_exceedance'] if new else None))
                if new is not None:active[policy]=new
            except NoRouteError as exc:events.append(dict(strength=strength,policy=policy,action='no_feasible',changed=False,feasible=False))
    pd.DataFrame(events).to_csv(output/'stable_updates.csv',index=False,encoding='utf-8-sig')
    # Controlled corridor experiment: small cost changes should not force
    # repeated route switches, while a subsequent unsafe corridor must do so.
    def corridor_field(sign,unsafe=False):
        n=9;r,c=np.indices((n,n));speed=np.ones((n,n))
        speed[r<4]+=sign*.6;speed[r>4]-=sign*.6
        if unsafe:speed[r>4]=12
        fields=dict(wind_speed=speed,wind_direction=np.full((n,n),90.),gust=np.full((n,n),2.),
                    rain=np.zeros((n,n)),visibility=np.full((n,n),10000.),temperature=np.full((n,n),20.),humidity=np.full((n,n),50.))
        return WeatherGrid(fields,100,30,120,blocked={(r,4) for r in range(2,7)},residual_model=ResidualDistribution(['gust'],np.zeros((32,1))))
    calm=corridor_field(1);start=(4,0);goal=(4,8)
    initial=budget_route(ScenarioWeather(calm,profile,weights,opts),start,goal);pair={'always':initial,'stable':initial};corridor=[]
    for sign,unsafe in [(-1,False),(1,False),(-1,False),(1,False),(-1,False),(1,True)]:
        for policy in pair:
            old=pair[policy];engine=ScenarioWeather(corridor_field(sign,unsafe),profile,weights,opts)
            if policy=='stable':new,decision=stable_update(engine,old.nodes);action=decision['action']
            else:new=budget_route(engine,start,goal);action='recompute'
            corridor.append(dict(policy=policy,sign=sign,unsafe=unsafe,action=action,changed=new is not None and new.nodes!=old.nodes,
                                  feasible=new is not None,exceedance=new.budget_report['scenario_exceedance'] if new else None))
            if new is not None:pair[policy]=new
    pd.DataFrame(corridor).to_csv(output/'corridor_updates.csv',index=False,encoding='utf-8-sig')
    report=dict(protocol=protocol,summary=summary,stability={p:{'adopted_changes':sum(e['changed'] for e in events if e['policy']==p),
        'feasible_updates':sum(e['feasible'] for e in events if e['policy']==p)} for p in active})
    report['controlled_corridor_stability']={p:dict(adopted_changes=sum(e['changed'] for e in corridor if e['policy']==p),
        feasible_updates=sum(e['feasible'] for e in corridor if e['policy']==p)) for p in pair}
    (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report['summary']),flush=True);print(json.dumps(report['controlled_corridor_stability']),flush=True)


if __name__=='__main__':run()
