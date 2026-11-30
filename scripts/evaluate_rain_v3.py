"""Fixed 10% budget and zero-rain aircraft envelope: development and new holdout."""
from pathlib import Path
import sys,json,time,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
import scripts.evaluate_external_v2 as v2
from src.models.precipitation import attach_precipitation,precipitation_interval,artifact
from src.models.trajectory_scenarios import sample_draws
from src.planner.risk_budget import budget_route,ScenarioWeather
from src.planner.astar import NoRouteError

OUT=ROOT/'outputs/rain'
POLICIES=['additive_v2','interval_only','hard_only','hurdle_uncalibrated','hurdle_calibrated']

class IntervalRain:
    interval_constant=True
    metadata={'version':'interval_alignment_ablation'}
    def __init__(self,engine,nominal_only=False):self.engine=engine;self.nominal_only=nominal_only
    def point(self,node,seconds):
        hour=precipitation_interval(seconds);g=self.engine.frame(hour);raw=g.weather(node)['rain']
        if self.nominal_only:return raw,np.full(self.engine.options.samples,raw),float(raw>0)
        draws=sample_draws(self.engine.trajectory_draws,node,hour*3600,g.shape)
        sampled=np.maximum(0,raw+draws[:,self.engine.columns.index('rain')])
        return raw,sampled,float((sampled>0).mean())

class IntervalTruth:
    def __init__(self,engine):self.engine=engine
    def at(self,seconds):
        from copy import copy
        grid=copy(self.engine.at(seconds));grid.fields=dict(grid.fields)
        grid.fields['rain']=self.engine.frame(precipitation_interval(seconds)).fields['rain']
        return grid

def period(name):
    previous=v2.OUT
    if name=='spring':v2.OUT=OUT
    try:return v2.Period(name)
    finally:v2.OUT=previous

def run():
    sources=['src/models/precipitation.py','src/planner/risk_budget.py','scripts/evaluate_rain_v3.py',
        'scripts/train_precipitation_v3.py','outputs/rain/models/precipitation_hurdle.joblib','config/uav_profiles.yaml']
    protocol=dict(frozen_at=pd.Timestamp.now(tz='UTC').isoformat(),budget=.1,rain_safe_mm_h=0,
        aircraft='mavic3e_inspection',start=[6,6],goal=[14,14],hours_utc=[0,6],policies=POLICIES,
        development_months=['2026-01','2026-07'],new_holdout_month='2026-04',calibration_source='2025 train + early validation',
        max_duration_s=1890,max_energy_wh=53.9,samples=256,max_expansions=1500,
        reference_rain_support='forward exposed hour accumulation; all positive reference precipitation counts',
        hashes={s:hashlib.sha256((ROOT/s).read_bytes()).hexdigest() for s in sources})
    path=OUT/'evaluation_protocol.json'
    if path.exists():
        if json.loads(path.read_text())['hashes']!=protocol['hashes']:raise ValueError('冻结实现已改变，不能混合记录')
    else:path.write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    rows=[]
    for name,month,count,partition in [('winter','2026-01',31,'development'),('summer','2026-07',31,'development'),('spring','2026-04',30,'holdout')]:
        p=period(name);profile=p.profiles['mavic3e_inspection']
        assert profile['rain_safe_mm_h']==0
        for day in pd.date_range(month+'-01',periods=count,tz='UTC'):
            target=OUT/'daily'/f'{day.date()}.json';target.parent.mkdir(exist_ok=True)
            if target.exists():rows+=json.loads(target.read_text());continue
            records=[]
            for hour in [0,6]:
                stamp=day+pd.Timedelta(hours=hour)
                for policy in POLICIES:
                    began=time.monotonic();e=p.engine(stamp,'full',profile)
                    if policy in ['interval_only','hard_only']:e.precipitation=IntervalRain(e,policy=='hard_only')
                    elif policy.startswith('hurdle'):attach_precipitation(e,e.scenario_bank,80,calibrated=policy=='hurdle_calibrated')
                    row=dict(time=str(stamp),day=str(day.date()),partition=partition,policy=policy,feasible=False,
                        start_rain_probability=e.point((6,6),0,45)[1]['rain'].bit_count()/256)
                    try:
                        route=budget_route(e,(6,6),(14,14))
                        truth=p.truth(stamp,profile)
                        breach,factors,risk=v2.reference_check(route,IntervalTruth(truth),profile,p.weights)
                        legacy,_,_=v2.reference_check(route,truth,profile,p.weights)
                        row.update(feasible=True,reference_exceeded=breach,reference_factors=factors,legacy_reference_exceeded=legacy,
                            scenario_exceedance=route.budget_report['scenario_exceedance'],rain_exceedance=route.budget_report['factor_exceedance']['rain'],
                            duration_s=route.duration_s,energy_wh=route.energy_wh,path=route.nodes)
                    except NoRouteError as exc:row['reason']=str(exc)
                    row['seconds']=time.monotonic()-began;records.append(row)
            target.write_text(json.dumps(records,ensure_ascii=False),encoding='utf-8');rows+=records
            print(day.date(),len(rows),'records',flush=True)
    data=pd.DataFrame(rows);data.to_csv(OUT/'cases.csv',index=False,encoding='utf-8-sig')
    summary=[]
    for (partition,policy),group in data.groupby(['partition','policy'],sort=False):
        done=group[group.feasible];summary.append(dict(partition=partition,policy=policy,tasks=len(group),completed=len(done),
            reference_exceeded=int(done.reference_exceeded.sum()) if len(done) else 0,
            legacy_reference_exceeded=int(done.legacy_reference_exceeded.sum()) if len(done) else 0,
            reference_clear=int((done.reference_exceeded==False).sum()),p95_seconds=float(group.seconds.quantile(.95))))
    result=dict(protocol=protocol,summary=summary)
    (OUT/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(summary),flush=True)
if __name__=='__main__':run()
