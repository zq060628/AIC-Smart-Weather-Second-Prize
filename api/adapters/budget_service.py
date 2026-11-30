"""Shared risk-budget application service for HTTP and Streamlit clients."""
import bisect
from uuid import uuid4
import pandas as pd

from src.planner.risk_budget import BudgetOptions,ScenarioWeather,budget_route,stable_update


def options(request):
    from api.adapters.core_adapter import configs
    profile=configs()[1][request.uav_profile]
    return BudgetOptions(budget=request.risk_budget,samples=request.scenario_samples,time_aware=request.time_aware,
                         max_duration_s=min(request.max_duration_minutes*60,profile.get('mission_duration_limit_s',float('inf'))),
                         max_energy_wh=min(request.max_energy_wh,profile.get('usable_energy_wh',float('inf'))),
                         max_turn_deg=request.max_turn_deg)


def weather_engine(request,grid,profile,weights,storm=False,decision_time=None):
    from api.adapters.core_adapter import build_grid,configs
    from src.data.live_weather import regional_forecast
    from api.adapters.spatial_weather import localized_forecast
    cutoff=decision_time if decision_time is not None else getattr(request,'decision_time',None)
    cutoff=pd.Timestamp(cutoff) if cutoff is not None else getattr(grid,'valid_time',None)
    if request.mode=='REAL_HISTORICAL':
        if cutoff>grid.valid_time:
            raise ValueError('决策时刻不能晚于候选起飞时刻')
        if grid.information_time>cutoff:
            raise ValueError('候选预报在所选决策时刻尚不可用')
    def provider(offset):
        if request.mode=='LIVE_FORECAST':
            target=grid.valid_time+pd.Timedelta(hours=offset)
            batch=getattr(grid,'forecast_batch',None)
            if batch is not None:
                from src.evaluation.real_backtest import snapshot_to_grid
                snapshot=batch[batch.time.eq(target)&batch.height_m.eq(request.altitude_m)]
                next_grid=snapshot_to_grid(snapshot,configs()[2],residual=grid.residual_model)
                next_grid.valid_time=target;next_grid.information_time=grid.information_time
            else:
                next_grid=regional_forecast.grid(configs()[2],request.altitude_m,0,grid.residual_model,now=target)
            if request.spatial_weather:next_grid=localized_forecast(next_grid,request.altitude_m)
        else:
            next_grid=build_grid(request.mode,request.altitude_m,request.hour+offset,storm=storm,
                                optimized=request.optimized,spatial_weather=request.spatial_weather)
        if request.mode=='REAL_HISTORICAL' and next_grid.information_time>cutoff:
            raise ValueError('后续航段预报在当前决策时刻尚不可用')
        return next_grid
    bank=None;calibration=None
    if request.mode!='DEMO_SYNTHETIC':
        from src.models.scenario_calibration import select_bank
        bank,calibration=select_bank(grid,request.altitude_m,cutoff)
    observation=None
    if request.scenario_model=='trajectory' and request.mode!='DEMO_SYNTHETIC':
        from src.models.trajectory_scenarios import select_trajectory_bank,prior_visibility
        if request.observation_assist:
            if request.mode=='REAL_HISTORICAL':
                from src.data.station_observations import replay_observations
                observation=prior_visibility(replay_observations(),cutoff)
            else:
                from src.data.station_observations import live_visibility
                observation=live_visibility(cutoff)
        if observation and (pd.Timestamp(grid.valid_time)-pd.Timestamp(observation['observed_at'])).total_seconds()>5400:
            observation=None
        bank=select_trajectory_bank(grid,request.altitude_m,cutoff,observation)
        calibration=dict(bank.metadata)
    if observation:
        from copy import copy
        def anchored(source):
            result=copy(source);result.fields={**source.fields,'visibility':source.fields['visibility']*0+observation['value']}
            return result
        original_provider=provider
        provider=lambda offset:anchored(original_provider(offset))
        grid=anchored(grid)
    engine=ScenarioWeather(grid,profile,weights,options(request),provider,bank)
    engine.decision_time=cutoff
    engine.observation=observation
    if calibration:engine.calibration=calibration
    if request.scenario_model=='trajectory' and request.precipitation_model=='hurdle' and request.mode!='DEMO_SYNTHETIC':
        from src.models.precipitation import attach_precipitation
        attach_precipitation(engine,bank,request.altitude_m)
    return engine


def optimize_budget_options(request):
    from api.adapters.core_adapter import build_grid,configs,historical_timeline
    from api.schemas import MissionRequest,RiskPolicy
    from src.planner.astar import NoRouteError
    cfg,profiles,_=configs();rows=[]
    start=(request.start.row,request.start.col) if request.start else (2,2)
    goal=(request.goal.row,request.goal.col) if request.goal else (18,18)
    first=build_grid('REAL_HISTORICAL',request.altitudes_m[0],request.start_hour,optimized=True,spatial_weather=request.spatial_weather)
    policy={name:getattr(request,name) for name in RiskPolicy.model_fields}
    hours=[f['hour'] for f in historical_timeline()['frames'] if request.start_hour<=f['hour']<request.start_hour+request.horizon_hours]
    for hour in hours:
        for altitude in sorted(set(request.altitudes_m)):
            row=dict(hour=hour,altitude_m=altitude,feasible=False,score=None,
                     decision_time=first.valid_time.isoformat())
            try:
                req=MissionRequest(**policy,hour=hour,altitude_m=altitude,spatial_weather=request.spatial_weather,
                                   uav_profile=request.uav_profile,decision_time=first.valid_time)
                grid=build_grid(req.mode,altitude,hour,optimized=True,spatial_weather=request.spatial_weather)
                if grid.information_time>first.valid_time:raise ValueError('候选预报尚不可用')
                engine=weather_engine(req,grid,profiles[request.uav_profile],cfg['risk']['weights'],decision_time=first.valid_time)
                route=budget_route(engine,start,goal)
                row.update(feasible=route.feasible,score=(route.duration_s+2*route.energy_wh)/3600+request.delay_penalty*(hour-request.start_hour),
                           expected_risk=route.expected_risk,uncertainty=route.uncertainty_exposure,distance_m=route.distance_m,
                           duration_s=route.duration_s,energy_wh=route.energy_wh,scenario_exceedance=route.budget_report['scenario_exceedance'],
                           budget=request.risk_budget,valid_time=str(grid.valid_time),information_time=str(grid.information_time),reason='满足整程情景预算与任务约束')
            except (NoRouteError,ValueError) as exc:row['reason']=str(exc)
            rows.append(row)
    feasible=[row for row in rows if row['feasible']]
    return dict(best=min(feasible,key=lambda x:(x['score'],x['hour'],x['energy_wh'])) if feasible else None,candidates=rows,
                candidate_count=len(rows),feasible_count=len(feasible),decision_time=str(first.valid_time),spatial_weather=request.spatial_weather,
                objective='minimize flight-time/energy cost plus waiting cost subject to whole-route scenario budget',
                availability_basis='all forecast information times precede common decision cutoff',budget_enabled=True,risk_budget=request.risk_budget)


def add_budget_route(request,grid,profile,weights,routes,failures,start,goal,engine=None):
    from src.planner.astar import NoRouteError
    engine=engine or weather_engine(request,grid,profile,weights)
    try:
        routes['budget']=budget_route(engine,start,goal)
    except (NoRouteError,ValueError) as exc:
        failures['budget']=str(exc)
    for name,route in routes.items():
        if name=='budget':continue
        try:
            evaluated=engine.evaluate(route.nodes)
            route.budget_report={**evaluated.budget_report,'evaluated_duration_s':evaluated.duration_s,'evaluated_energy_wh':evaluated.energy_wh}
        except ValueError as exc:
            route.budget_report={'meets_budget':False,'budget':request.risk_budget,'reason':str(exc)}


def scenario_field(payload,engine,heading=45.):
    from src.risk.probabilistic import risk_contributions
    for cell in payload['cells']:
        weather,events,_,contributions=engine.point((cell['row'],cell['col']),0,heading)
        mask=0
        for value in events.values():mask|=value
        cell['scenario_exceedance']=mask.bit_count()/engine.options.samples
        # All map statistics must describe the same weather revision and draws.
        # The snapshot evaluator uses another residual model and sample count.
        scores=sum(contributions.values())
        cell.update(weather)
        cell.update(risk=float(scores.mean()),uncertainty=float(scores.std()),
                    point_risk=float(sum(risk_contributions(weather,heading,engine.profile,engine.weights).values())),
                    exceedance_frequency=float((scores>payload.get('risk_score_threshold',.85)).mean()))
    payload['risk_budget']=engine.options.budget
    payload.update(heading_deg=heading,risk_basis='joint_scenarios',risk_samples=engine.options.samples)
    valid=getattr(engine.at(0),'valid_time',None)
    payload['evaluation_time']=valid.isoformat() if valid is not None else None
    if getattr(engine,'precipitation',None) is not None:
        from src.models.precipitation import precipitation_interval
        interval=precipitation_interval(engine.time_offset_s if engine.options.time_aware else 0)
        base=pd.Timestamp(engine.initial.valid_time)
        payload['rain_window_start']=(base+pd.Timedelta(hours=interval-1)).isoformat()
        payload['rain_window_end']=(base+pd.Timedelta(hours=interval)).isoformat()
    return payload


def refresh_budget(request):
    from api.adapters.core_adapter import (MISSIONS,ROUTES,build_grid,configs,route_payload,risk_field_payload,
                                           mission_metadata,route_decision)
    mission=MISSIONS[request.mission_id]
    original=mission.get('stable_active',mission['routes'].get('budget'))
    if original is None:raise ValueError('当前任务尚无风险预算路线，请先生成可行任务')
    current=mission.get('stable_request',mission['request'])
    if request.weather_hour is not None and current.mode != 'REAL_HISTORICAL' and request.weather_hour > 47:
        raise ValueError('实时预报和模拟模式的时间偏移必须在 0—47 小时')
    update=current.model_copy(update={'hour':request.weather_hour if request.weather_hour is not None else current.hour,
                                      'decision_time':None,
                                      'refresh_weather':current.mode=='LIVE_FORECAST'})
    if request.event and update.mode!='DEMO_SYNTHETIC':raise ValueError('天气事件用于模拟模式；历史模式可推进天气时刻')
    times=getattr(original,'arrival_seconds',None)
    index=min(len(original.nodes)-2,max(0,bisect.bisect_right(times,times[-1]*request.current_fraction)-1)) if len(original.nodes)>1 else 0
    remaining=original.nodes[index:]
    from src.utils.geo import bearing
    incoming=bearing(original.nodes[index-1],original.nodes[index]) if index else original.budget_report.get('initial_heading')
    used_time=times[index] if times else 0.
    used_energy=original.energy_wh*used_time/max(original.duration_s,1e-9)
    effective=options(current)
    update=update.model_copy(update={'max_duration_minutes':max(.001,(effective.max_duration_s-used_time)/60),
                                     'max_energy_wh':max(.001,effective.max_energy_wh-used_energy)})
    grid=build_grid(update.mode,update.altitude_m,update.hour,storm=request.event,optimized=update.optimized,
                    spatial_weather=update.spatial_weather,refresh=update.refresh_weather)
    cfg=configs()[0];engine=weather_engine(update,grid,mission['profile'],cfg['risk']['weights'],request.event)
    previous_base=mission.get('stable_base_valid_time',getattr(mission['grid'],'valid_time',None))
    next_base=getattr(grid,'valid_time',None)
    elapsed=mission.get('stable_clock_offset',0.)+used_time
    engine.time_offset_s=max(0.,(previous_base+pd.Timedelta(seconds=elapsed)-next_base).total_seconds()) if previous_base is not None and next_base is not None else max(0.,(current.hour-update.hour)*3600+elapsed)
    route,decision=stable_update(engine,remaining,request.switch_cost_s,request.minimum_gain,incoming)
    decision.update(current_index=index,current_node=list(remaining[0]),forecast_valid_time=str(getattr(grid,'valid_time','')))
    decision.update(consumed_duration_s=used_time,consumed_energy_wh=used_energy,
                    remaining_duration_s=update.max_duration_minutes*60,remaining_energy_wh=update.max_energy_wh,
                    budget_scope='remaining route at this forecast update')
    payload=None
    if route is not None:
        rid=f'{request.mission_id}:budget-update:{uuid4().hex[:8]}'
        payload=route_payload(route,grid,update.altitude_m,rid)
        payload['decision']=route_decision(engine.at(0),route,mission['profile'],update.mode)
        ROUTES[rid]=(request.mission_id,rid)
        mission.setdefault('replan_snapshots',{})[rid]={'route':route,'grid':engine.at(0),'payload':payload}
        while len(mission['replan_snapshots'])>8:
            oldest=next(iter(mission['replan_snapshots']));del mission['replan_snapshots'][oldest];ROUTES.pop(oldest,None)
    mission['stable_active']=route if route is not None else engine.evaluate(remaining,incoming)
    # Keep the weather revision/draws for alternate map headings, not search caches.
    engine.edges.clear()
    mission['stable_engine']=engine
    mission['stable_request']=update;mission['stable_clock_offset']=engine.time_offset_s;mission['stable_base_valid_time']=next_base
    grid=engine.at(0);mission['stable_grid']=grid
    history=mission.setdefault('stable_history',[]);history.append(decision);history[:]=history[-20:]
    return dict(mission_id=request.mission_id,route=payload,decision=decision,history=history,
                metadata=mission_metadata(grid,update,mission['profile'],engine),
                risk_field=scenario_field(risk_field_payload(grid,mission['profile'],cfg['risk']['weights'],cfg['risk']['critical']),engine))
