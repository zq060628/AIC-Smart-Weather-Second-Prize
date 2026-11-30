"""Post-evaluation sensitivity analysis; no model refit or default selection."""
from pathlib import Path
import sys,json,time
from dataclasses import replace
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
from scripts.evaluate_external_v2 import Period,PATHS,OUT,reference_check
from src.planner.risk_budget import budget_route
from src.planner.astar import NoRouteError

def run():
    protocol={'scope':'post-evaluation budget sensitivity; no fitting or default-policy selection','budgets':[.05,.20,.30],
        'months':['2026-01','2026-07'],'hours_utc':[0,6],'routes':PATHS,'default_budget_unchanged':.10}
    (OUT/'frontier_protocol.json').write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    rows=[]
    for name,month in [('winter','2026-01'),('summer','2026-07')]:
        p=Period(name);profile=p.profiles['demo_quad']
        for day in pd.date_range(month+'-01',periods=31,tz='UTC'):
            for hour in [0,6]:
                t=day+pd.Timedelta(hours=hour)
                for route_id,(start,goal) in enumerate(PATHS):
                    for budget in protocol['budgets']:
                        e=p.engine(t,'full');e.options=replace(e.options,budget=budget)
                        row=dict(day=str(day.date()),time=str(t),route_id=route_id,budget=budget,feasible=False)
                        try:
                            r=budget_route(e,start,goal);breach,factors,_=reference_check(r,p.truth(t,profile),profile,p.weights)
                            row.update(feasible=True,reference_exceeded=breach,reference_factors=factors,duration_s=r.duration_s,energy_wh=r.energy_wh)
                        except NoRouteError:pass
                        rows.append(row)
            print(day.date(),'sensitivity complete',flush=True)
    frame=pd.DataFrame(rows);frame.to_csv(OUT/'budget_frontier_cases.csv',index=False,encoding='utf-8-sig')
    summary=[]
    for budget,group in frame.groupby('budget'):
        done=group[group.feasible];summary.append(dict(budget=budget,tasks=len(group),completed=len(done),reference_exceeded=int(done.reference_exceeded.sum())))
    (OUT/'budget_frontier_summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    print(json.dumps(summary),flush=True)
if __name__=='__main__':run()
