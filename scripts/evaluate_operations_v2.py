"""Documented aircraft tasks and real historical weather-update sequences."""
from pathlib import Path
import sys,json,hashlib,time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
from scripts.evaluate_external_v2 import Period,reference_check,OUT
from src.planner.risk_budget import budget_route,stable_update
from src.planner.astar import NoRouteError

def run():
    protocol=dict(created_at=pd.Timestamp.now(tz='UTC').isoformat(),aircraft='mavic3e_inspection',
        task='inspection transfer',endpoints=[[6,6],[14,14]],months=['2026-01','2026-07'],hours=[0,6],
        stability_days=[5,15,25],stability_updates_hours=[1,2,3,4,5,6],stability_budget=.20,
        interpretation='weather-update decisions before execution; fixed endpoints, not real flight telemetry',
        script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    (OUT/'operations_protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    tasks=[];events=[]
    for name,month in [('winter','2026-01'),('summer','2026-07')]:
        p=Period(name);profile=p.profiles['mavic3e_inspection']
        for day in pd.date_range(month+'-01',periods=31,tz='UTC'):
            for hour in [0,6]:
                t=day+pd.Timedelta(hours=hour);row=dict(time=str(t),profile='mavic3e_inspection',feasible=False)
                e=p.engine(t,'full',profile)
                try:
                    r=budget_route(e,(6,6),(14,14));breach,factors,risk=reference_check(r,p.truth(t,profile),profile,p.weights)
                    row.update(feasible=True,reference_exceeded=breach,reference_factors=factors,duration_s=r.duration_s,energy_wh=r.energy_wh,
                        scenario_exceedance=r.budget_report['scenario_exceedance'],reserve_remaining_wh=77-r.energy_wh)
                except NoRouteError as exc:row['reason']=str(exc)
                tasks.append(row)
            if day.day not in [5,15,25]:continue
            from dataclasses import replace
            e=p.engine(day,'full');e.options=replace(e.options,budget=.2)
            try:initial=budget_route(e,(2,2),(18,18))
            except NoRouteError:
                events.append(dict(day=str(day.date()),policy='both',hour=0,action='initial_unavailable',changed=False,feasible=False));continue
            active={'always':initial,'stable':initial}
            for hour in range(1,7):
                for policy in active:
                    engine=p.engine(day+pd.Timedelta(hours=hour),'full');engine.options=replace(engine.options,budget=.2)
                    old=active[policy];row=dict(day=str(day.date()),hour=hour,policy=policy,feasible=False,changed=False)
                    try:
                        if policy=='stable':route,decision=stable_update(engine,old.nodes);action=decision['action']
                        else:route=budget_route(engine,old.nodes[0],old.nodes[-1]);action='recompute'
                        if route:
                            row.update(feasible=True,changed=route.nodes!=old.nodes,action=action,duration_s=route.duration_s,energy_wh=route.energy_wh)
                            active[policy]=route
                        else:row['action']='no_feasible'
                    except NoRouteError:row['action']='no_feasible'
                    events.append(row)
        print(name,'operations complete',flush=True)
    frame=pd.DataFrame(tasks);frame.to_csv(OUT/'aircraft_tasks.csv',index=False,encoding='utf-8-sig')
    ev=pd.DataFrame(events);ev.to_csv(OUT/'historical_updates.csv',index=False,encoding='utf-8-sig')
    done=frame[frame.feasible]
    report=dict(protocol=protocol,aircraft_tasks=len(frame),aircraft_completed=len(done),
        aircraft_reference_exceeded=int(done.reference_exceeded.sum()) if len(done) else 0,
        max_duration_s=float(done.duration_s.max()) if len(done) else None,max_energy_wh=float(done.energy_wh.max()) if len(done) else None,
        stability={policy:dict(updates=len(group),feasible=int(group.feasible.sum()),switches=int(group.changed.sum())) for policy,group in ev.groupby('policy')})
    (OUT/'operations_summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report),flush=True)
if __name__=='__main__':run()
