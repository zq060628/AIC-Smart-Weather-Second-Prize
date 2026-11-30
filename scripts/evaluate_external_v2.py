"""Predeclared winter/summer evaluation; no fitting on external outcomes."""
from pathlib import Path
import sys,json,time,hashlib,platform
from copy import copy
from dataclasses import replace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
from api.adapters.core_adapter import configs
from api.adapters.spatial_weather import localized_forecast
from src.evaluation.real_backtest import snapshot_to_grid
from src.models.replay_service import hybrid_replay_artifacts
from src.models.trajectory_scenarios import select_trajectory_bank,prior_visibility
from src.models.scenario_calibration import select_bank
from src.models.uncertainty import ResidualDistribution
from src.planner.risk_budget import ScenarioWeather,BudgetOptions,budget_route,stable_update
from src.planner.astar import astar,NoRouteError

OUT=ROOT/'outputs/validation'
POLICIES=['raw_hard','hybrid_hard','fixed_margin','legacy_budget','trajectory_no_observation','full','full_no_ai','full_static','full_unconditional']
PATHS=[((2,2),(18,18)),((2,18),(18,2))]

def freeze():
    sources=['src/planner/risk_budget.py','src/models/trajectory_scenarios.py','src/models/scenario_calibration.py',
             'scripts/evaluate_external_v2.py','outputs/validation/models/trajectory_scenarios.joblib','config/uav_profiles.yaml']
    protocol=dict(frozen_at=pd.Timestamp.now(tz='UTC').isoformat(),policies=POLICIES,months=['2026-01','2026-07'],hours_utc=[0,6],routes=PATHS,
        profile='demo_quad',height_m=80,budget=.10,samples=256,max_expansions=1500,spatial=True,
        metrics=['completion','reference_exceeded_among_completed','reference_clear_completed_per_task','duration','energy','p95_seconds'],
        bootstrap=dict(unit='UTC day',repetitions=2000,seed=2026),observation_latency_minutes=10,
        models_fitted_on='2025 validation only',python=platform.python_version(),
        hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in sources})
    path=OUT/'evaluation_protocol.json'
    if path.exists():
        previous=json.loads(path.read_text())
        if previous['hashes']!=protocol['hashes']:raise ValueError('冻结协议的实现已变更；请使用新的实验版本')
    else:path.write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    return protocol

def reference_check(route,truth,profile,weights):
    from src.utils.geo import bearing
    from src.risk.probabilistic import risk_contributions
    violated=set();risk=[]
    for i,(a,b) in enumerate(zip(route.nodes,route.nodes[1:])):
        heading=bearing(a,b)
        for frac in [0,.25,.5,.75,1]:
            node=tuple(a[k]+frac*(b[k]-a[k]) for k in (0,1))
            second=route.arrival_seconds[i]+frac*(route.arrival_seconds[i+1]-route.arrival_seconds[i])
            weather=truth.at(second).weather(node)
            if not all(np.isfinite(v) for v in weather.values()):return None,[],None
            events={'wind':weather['wind_speed']>profile['wind_safe_mps'],
                'crosswind':abs(weather['wind_speed']*np.sin(np.deg2rad(weather['wind_direction']-heading)))>profile['crosswind_safe_mps'],
                'gust':weather['gust']>profile['gust_safe_mps'],'rain':weather['rain']>profile['rain_safe_mm_h'],
                'visibility':weather['visibility']<profile['visibility_safe_m']}
            violated.update(k for k,v in events.items() if v)
            risk.append(sum(risk_contributions(weather,heading,profile,weights).values()))
    return bool(violated),sorted(violated),float(np.mean(risk))

class Period:
    def __init__(self,name):
        self.cfg,self.profiles,self.validation=configs();self.weights=self.cfg['risk']['weights']
        self.raw=pd.read_parquet(OUT/f'{name}_pairs.parquet');self.raw.time=pd.to_datetime(self.raw.time,utc=True)
        self.obs=pd.read_parquet(OUT/f'{name}_observations.parquet');self.obs.time=pd.to_datetime(self.obs.time,utc=True)
        model,banks,_=hybrid_replay_artifacts();self.banks=banks
        cols=[c for c in self.raw if not c.endswith('_reference') and not c.startswith('pair_usable')]
        self.predicted=model.predict(self.raw[cols]);self.corrected={True:self.predicted,False:self.raw[cols]}
        self.frames={};self.refs={}
    def grid(self,t,ai=True):
        key=(t,ai)
        if key not in self.frames:
            data=self.corrected[ai];snapshot=data[data.time.eq(t)&data.height_m.eq(80)]
            if ai:bank=self.banks[80]
            else:
                from api.adapters.core_adapter import real_artifacts
                bank=real_artifacts()[1][80]
            g=snapshot_to_grid(snapshot,self.validation,residual=bank);g.valid_time=t;g.information_time=t-pd.Timedelta(hours=24)
            self.frames[key]=localized_forecast(g,80)
        return self.frames[key]
    def reference(self,t):
        if t not in self.refs:
            snapshot=self.raw[self.raw.time.eq(t)&self.raw.height_m.eq(80)]
            self.refs[t]=snapshot_to_grid(snapshot,self.validation,reference=True)
            self.refs[t].residual_model=ResidualDistribution(['gust'],np.zeros((32,1)))
        return self.refs[t]
    def engine(self,t,policy,profile=None):
        profile=profile or self.profiles['demo_quad'];ai=policy not in ['raw_hard','full_no_ai']
        grid=self.grid(t,ai);observation=None
        if policy in ['full','full_no_ai','full_static','full_unconditional']:observation=prior_visibility(self.obs,t)
        def provider(offset):
            source=self.grid(t+pd.Timedelta(hours=offset),ai)
            if source.information_time>t:raise ValueError('预报尚不可用')
            result=copy(source);result.fields=dict(source.fields)
            if observation:result.fields['visibility']=np.full(source.shape,observation['value'])
            return result
        if policy in ['trajectory_no_observation','full','full_no_ai','full_static','full_unconditional']:
            bank=select_trajectory_bank(grid,80,t,observation)
            if policy=='full_unconditional':
                from src.models.trajectory_scenarios import trajectory_artifact
                bank=trajectory_artifact()['banks'][(grid.residual_model.metadata['correction'],bool(observation))][80]
        else:bank,_=select_bank(grid,80,t)
        opts=BudgetOptions(budget=.1,samples=256,time_aware=policy!='full_static',max_expansions=1500,
            max_duration_s=min(3600,profile.get('mission_duration_limit_s',3600)),max_energy_wh=min(240,profile.get('usable_energy_wh',240)))
        engine=ScenarioWeather(provider(0),profile,self.weights,opts,provider,bank);engine.observation=observation
        engine.calibration=bank.metadata
        engine.scenario_bank=bank
        return engine
    def truth(self,t,profile):return ScenarioWeather(self.reference(t),profile,self.weights,BudgetOptions(samples=32),lambda i:self.reference(t+pd.Timedelta(hours=i)))

def summarize(frame):
    rows=[]
    for policy,group in frame.groupby('policy',sort=False):
        done=group[group.feasible];known=done[done.reference_exceeded.notna()]
        rows.append(dict(policy=policy,tasks=len(group),completed=len(done),reference_evaluated=len(known),
            reference_exceeded=int(known.reference_exceeded.astype(bool).sum()),reference_clear=int((~known.reference_exceeded.astype(bool)).sum()),
            completion_rate=len(done)/len(group),clear_completion_rate=(~known.reference_exceeded.astype(bool)).sum()/len(group),
            mean_duration_s=float(done.duration_s.mean()) if len(done) else None,mean_energy_wh=float(done.energy_wh.mean()) if len(done) else None,
            p95_seconds=float(group.seconds.quantile(.95))))
    return rows

def run():
    protocol=freeze();records=[]
    for name,month in [('winter','2026-01'),('summer','2026-07')]:
        period=Period(name);profile=period.profiles['demo_quad']
        for day in pd.date_range(month+'-01',periods=31,tz='UTC'):
            dayfile=OUT/'daily'/f'{day.date()}.json';dayfile.parent.mkdir(exist_ok=True)
            if dayfile.exists():records+=json.loads(dayfile.read_text());continue
            dayrows=[]
            for hour in [0,6]:
                t=day+pd.Timedelta(hours=hour)
                for route_id,(start,goal) in enumerate(PATHS):
                    for policy in POLICIES:
                        began=time.monotonic();row=dict(day=str(day.date()),period=name,time=str(t),route_id=route_id,policy=policy,feasible=False)
                        engine=period.engine(t,policy)
                        try:
                            if policy in ['raw_hard','hybrid_hard','fixed_margin']:
                                limits=dict(profile)
                                if policy=='fixed_margin':
                                    for k in ['wind_safe_mps','gust_safe_mps','crosswind_safe_mps','rain_safe_mm_h']:limits[k]*=.8
                                route=astar(engine.initial,start,goal,limits,period.weights,mode='robust',enforce_physical_limits=True)
                                route=engine.evaluate(route.nodes)
                                # Baselines obey identical physical/resources, but do not impose scenario budgets.
                                from src.utils.geo import bearing
                                from src.planner.risk_budget import turn_angle
                                turn_failed=any(turn_angle(bearing(route.nodes[i-1],route.nodes[i]),bearing(route.nodes[i],route.nodes[i+1]))>90 for i in range(1,len(route.nodes)-1))
                                if not route.budget_report['nominal_thresholds_passed'] or route.duration_s>3600 or route.energy_wh>240 or turn_failed:raise NoRouteError('任务约束未满足')
                            else:route=budget_route(engine,start,goal)
                            breached,factors,risk=reference_check(route,period.truth(t,profile),profile,period.weights)
                            row.update(feasible=True,reference_exceeded=breached,reference_factors=factors,reference_risk=risk,
                                scenario_exceedance=route.budget_report['scenario_exceedance'],duration_s=route.duration_s,energy_wh=route.energy_wh,
                                distance_m=route.distance_m,path=route.nodes,observation=engine.observation)
                            if engine.trajectory_draws is not None:
                                # Independent Monte Carlo draw for audit, never used to choose the route.
                                source=engine.trajectory_draws
                                # Audit against the complete selected bank, not just planning draws.
                                engine.trajectory_draws=engine.scenario_bank.draw_trajectories(256,2026)
                                row['resampled_exceedance']=engine.evaluate(route.nodes).budget_report['scenario_exceedance']
                                engine.trajectory_draws=source
                        except NoRouteError as exc:row['reason']=str(exc)
                        row['seconds']=time.monotonic()-began;dayrows.append(row)
            dayfile.write_text(json.dumps(dayrows,ensure_ascii=False),encoding='utf-8');records+=dayrows
            print(day.date(),'completed',len(records),'records',flush=True)
    frame=pd.DataFrame(records);frame.to_csv(OUT/'external_cases.csv',index=False,encoding='utf-8-sig')
    rows=summarize(frame);pd.DataFrame(rows).to_csv(OUT/'external_summary.csv',index=False)
    metrics=frame.assign(clear=frame.feasible & frame.reference_exceeded.eq(False))
    paired=metrics.groupby(['day','policy']).clear.mean().unstack();rng=np.random.default_rng(2026);ci={}
    for policy in POLICIES:
        delta=(paired['full']-paired[policy]).to_numpy();samples=rng.choice(delta,size=(2000,len(delta)),replace=True).mean(axis=1)
        ci[policy]=dict(clear_completion_delta=float(delta.mean()),day_bootstrap_95=np.quantile(samples,[.025,.975]).tolist(),day_clusters=len(delta))
    report=dict(protocol=protocol,summary=rows,paired_clear_completion=ci)
    (OUT/'external_summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(rows),flush=True)

if __name__=='__main__':run()
