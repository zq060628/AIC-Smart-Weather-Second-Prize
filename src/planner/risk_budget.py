"""Time-aware, whole-route empirical weather-scenario budget search.

Each label carries the UNION of exceeded scenarios, rather than summing marginal
probabilities or constraining average risk. Search uses bounded nondominated
labels on a minute/heading state lattice. This is an empirical scenario constraint.
"""
from dataclasses import dataclass
import heapq
import math
from datetime import timedelta
from itertools import count

import numpy as np

from src.planner.astar import Route, NoRouteError
from src.planner.energy_model import estimate_segment
from src.planner.grid import WeatherGrid
from src.risk.probabilistic import risk_contributions
from src.utils.geo import bearing


@dataclass(frozen=True)
class BudgetOptions:
    budget: float = .10
    samples: int = 256
    time_aware: bool = True
    max_duration_s: float = 3600
    max_energy_wh: float = 240
    max_turn_deg: float = 90
    turn_seconds: float = 3
    max_expansions: int = 6000
    labels_per_state: int = 4

    def __post_init__(self):
        if not 0 <= self.budget <= 1 or self.samples < 32 or self.samples > 1024:
            raise ValueError("风险预算或情景数量超出范围")
        if min(self.max_duration_s,self.max_energy_wh,self.max_expansions,self.labels_per_state)<=0:
            raise ValueError("任务约束必须为正")
        if not 0 <= self.max_turn_deg <= 180 or self.turn_seconds < 0:
            raise ValueError("转向约束无效")


def event_mask(values):
    return int.from_bytes(np.packbits(np.asarray(values,dtype=np.uint8),bitorder="little").tobytes(),"little")


def turn_angle(previous, heading):
    return 0. if previous is None else abs((heading-previous+180)%360-180)


class ScenarioWeather:
    """One forecast revision and one joint residual draw shared across a flight."""
    def __init__(self, initial, profile, weights, options=None, provider=None,residual_bank=None):
        self.initial,self.profile,self.weights=initial,profile,weights
        self.options=options or BudgetOptions()
        self.provider=provider or (lambda hour: initial)
        self.frames={0:initial};self.minutes={};self.edges={}
        self.time_offset_s=0.
        if initial.residual_model is None:
            raise ValueError("风险预算规划需要匹配的气象残差分布")
        bank=residual_bank or initial.residual_model
        self.columns=bank.columns
        self.draws=bank.sample(self.options.samples,42)
        self.trajectory_draws=bank.draw_trajectories(self.options.samples,42) if hasattr(bank,'draw_trajectories') else None
        self.calibration=dict(group='height_only',fit_partition=bank.metadata.get('fit_partition','synthetic'))

    def frame(self,hour):
        if hour not in self.frames:
            grid=self.provider(hour)
            if grid.shape!=self.initial.shape:
                raise ValueError("预报时间序列网格不一致")
            self.frames[hour]=grid
        return self.frames[hour]

    def at(self,seconds):
        if not self.options.time_aware:return self.initial
        minute=max(0,int((seconds+self.time_offset_s)//60))
        if minute in self.minutes:return self.minutes[minute]
        hour,fraction=divmod(minute/60,1)
        a=self.frame(int(hour))
        if fraction==0:return a
        b=self.frame(int(hour)+1)
        fields={k:(1-fraction)*v+fraction*b.fields[k] for k,v in a.fields.items()}
        # Interpolate wind vectors, including across 359/0 degrees.
        u=(1-fraction)*a.fields['wind_speed']*np.sin(np.deg2rad(a.fields['wind_direction']))+fraction*b.fields['wind_speed']*np.sin(np.deg2rad(b.fields['wind_direction']))
        v=(1-fraction)*a.fields['wind_speed']*np.cos(np.deg2rad(a.fields['wind_direction']))+fraction*b.fields['wind_speed']*np.cos(np.deg2rad(b.fields['wind_direction']))
        fields['wind_speed']=np.hypot(u,v);fields['wind_direction']=np.rad2deg(np.arctan2(u,v))%360
        scale_a=a.uncertainty_scale if a.uncertainty_scale is not None else np.ones(a.shape)
        scale_b=b.uncertainty_scale if b.uncertainty_scale is not None else np.ones(b.shape)
        grid=WeatherGrid(fields,a.cell_size_m,a.latitude,a.longitude,blocked=a.blocked|b.blocked,
                         source=a.source,residual_model=a.residual_model,uncertainty_scale=(1-fraction)*scale_a+fraction*scale_b)
        for name in ('information_time','optimized','sample_point_count','provider_grid_point_count','refresh_interval_seconds','localization_metadata','scenario_context','forecast_batch'):
            if hasattr(self.initial,name):setattr(grid,name,getattr(self.initial,name))
        if hasattr(self.initial,'valid_time'):grid.valid_time=self.initial.valid_time+timedelta(minutes=minute)
        self.minutes[minute]=grid
        return grid

    def point(self,node,seconds,heading):
        grid=self.at(seconds);weather=grid.weather(node)
        scale=float(grid.sample(grid.uncertainty_scale,node)) if grid.uncertainty_scale is not None else 1.
        draws=self.draws
        if self.trajectory_draws is not None:
            from src.models.trajectory_scenarios import sample_draws
            draws=sample_draws(self.trajectory_draws,node,(seconds+self.time_offset_s) if self.options.time_aware else 0,self.initial.shape)
        sampled={name:np.full(self.options.samples,value) for name,value in weather.items()}
        for i,name in enumerate(self.columns):
            values=sampled[name]+draws[:,i]*(scale if name in {'wind_speed','gust','wind_direction'} else 1.)
            sampled[name]=values%360 if name=='wind_direction' else np.maximum(values,0)
        precipitation=getattr(self,'precipitation',None)
        if precipitation is not None:
            nominal,samples,probability=precipitation.point(node,seconds+self.time_offset_s)
            weather['rain']=nominal;sampled['rain']=samples
            weather['rain_probability']=probability
        def events(w):
            return {'wind':w['wind_speed']>self.profile['wind_safe_mps'],
                    'crosswind':np.abs(w['wind_speed']*np.sin(np.deg2rad(w['wind_direction']-heading)))>self.profile['crosswind_safe_mps'],
                    'gust':w['gust']>self.profile['gust_safe_mps'],
                    'rain':w['rain']>self.profile['rain_safe_mm_h'],
                    'visibility':w['visibility']<self.profile['visibility_safe_m']}
        masks={k:event_mask(v) for k,v in events(sampled).items()}
        contributions=risk_contributions(sampled,heading,self.profile,self.weights)
        return weather,masks,any(events(weather).values()),contributions

    def edge(self,a,b,elapsed,previous=None):
        heading=bearing(a,b);angle=turn_angle(previous,heading)
        # Cache minute-resolved WEATHER, not arrival times: elapsed is kept exact.
        key=(tuple(a),tuple(b),int(elapsed//60),previous)
        cached=self.edges.get(key)
        if cached is not None:return cached
        distance=math.dist(a,b)*self.initial.cell_size_m
        first=self.at(elapsed).weather(a)
        headwind=first['wind_speed']*math.cos(math.radians(first['wind_direction']-heading))
        travel,energy=estimate_segment(distance,headwind,self.profile)
        turn=self.options.turn_seconds*angle/90
        duration=travel+turn;energy+=self.profile['power_w']*turn/3600
        masks={k:0 for k in self.weights};physical=False;contributions={k:np.zeros(self.options.samples) for k in self.weights}
        peak=0.;weather=[]
        for fraction in (0.,.25,.5,.75,1.):
            node=tuple(a[i]+(b[i]-a[i])*fraction for i in (0,1))
            w,events,breach,values=self.point(node,elapsed+turn+travel*fraction,heading)
            weather.append(w);physical|=breach
            for k in masks:masks[k]|=events[k];contributions[k]+=values[k]/5
            peak=max(peak,float(sum(risk_contributions(w,heading,self.profile,self.weights).values())))
        union=0
        for mask in masks.values():union|=mask
        result=dict(mask=union,events=masks,physical=physical,contributions=contributions,
                    distance=distance,duration=duration,energy=energy,heading=heading,angle=angle,
                    peak=peak,weather=weather[2])
        self.edges[key]=result
        return result

    def evaluate(self,nodes,initial_heading=None):
        elapsed=energy=distance=0.;union=0;previous=initial_heading;physical=False;peak=0.;turns=0;turn_violation=False
        totals={k:np.zeros(self.options.samples) for k in self.weights};masks={k:0 for k in self.weights}
        times=[0.];segments=[]
        from src.planner.baselines import intersects_cell
        obstacle=any(node in self.initial.blocked for node in nodes)
        for index,(a,b) in enumerate(zip(nodes,nodes[1:])):
            obstacle|=any(intersects_cell(a,b,cell) for cell in self.initial.blocked)
            edge=self.edge(a,b,elapsed,previous)
            turn_violation|=edge['angle']>self.options.max_turn_deg+1e-9
            elapsed+=edge['duration'];energy+=edge['energy'];distance+=edge['distance']
            union|=edge['mask'];physical|=edge['physical'];peak=max(peak,edge['peak']);turns+=int(edge['angle']>1e-6)
            previous=edge['heading'];times.append(elapsed)
            for k in masks:masks[k]|=edge['events'][k];totals[k]+=edge['distance']*edge['contributions'][k]
            values={k:float(v.mean()) for k,v in edge['contributions'].items()};score=sum(values.values())
            w=edge['weather']
            segments.append(dict(index=index,start=a,end=b,heading_deg=previous,expected_risk=score,
                contributions=values,shares={k:v/score if score else 0 for k,v in values.items()},
                dominant_factor=max(values,key=values.get),crosswind_mps=abs(w['wind_speed']*math.sin(math.radians(w['wind_direction']-previous))),
                wind_speed_mps=w['wind_speed'],wind_direction_deg=w['wind_direction'],gust_mps=w['gust'],rain_mm_h=w['rain'],
                rain_probability=w.get('rain_probability'),
                visibility_m=w['visibility'],uncertainty=float(sum(edge['contributions'].values()).std()),
                arrival_s=elapsed,scenario_exceedance=union.bit_count()/self.options.samples))
        if len(nodes)==1:
            _,events,physical,values=self.point(nodes[0],0,0)
            for k in masks:masks[k]=events[k];union|=events[k];totals[k]=values[k]
        elif distance:totals={k:v/distance for k,v in totals.items()}
        risks=sum(totals.values());rate=union.bit_count()/self.options.samples
        feasible=(not physical and not obstacle and not turn_violation and rate<=self.options.budget+1e-12 and elapsed<=self.options.max_duration_s and energy<=self.options.max_energy_wh
                  and all(turn_angle(bearing(nodes[i-1],nodes[i]),bearing(nodes[i],nodes[i+1]))<=self.options.max_turn_deg+1e-9 for i in range(1,len(nodes)-1)))
        values={k:float(v.mean()) for k,v in totals.items()};score=sum(values.values())
        report=dict(budget=self.options.budget,scenario_exceedance=rate,failed_scenarios=union.bit_count(),samples=self.options.samples,
                    meets_budget=feasible,nominal_thresholds_passed=not physical,remaining_budget=self.options.budget-rate,
                    factor_exceedance={k:mask.bit_count()/self.options.samples for k,mask in masks.items()},
                    time_aware=self.options.time_aware,time_resolution_s=60,turn_count=turns,
                    max_duration_s=self.options.max_duration_s,max_energy_wh=self.options.max_energy_wh,
                    event_definition='any sampled point on any segment exceeds a vehicle weather limit',
                    uncertainty_basis='joint validation residual scenarios, shared across the route')
        report['calibration']=self.calibration
        report['precipitation_model']=getattr(getattr(self,'precipitation',None),'metadata',{'version':'additive_residual_v2'})
        report['observation']=getattr(self,'observation',None)
        if self.trajectory_draws is not None:report['uncertainty_basis']='joint consecutive validation residual blocks in space and time'
        report['initial_heading']=initial_heading
        report['forecast_elapsed_offset_s']=self.time_offset_s
        route=Route(list(nodes),distance,float(risks.mean()),peak,elapsed,energy,'budget',expected_risk=float(risks.mean()),
                    risk_std=float(risks.std()),risk_interval=[float(v) for v in np.quantile(risks,[.05,.95])],
                    high_risk_probability=float((risks>.85).mean()),uncertainty_exposure=float(risks.std()),feasible=feasible,
                    reason='' if feasible else '未满足整程风险预算、单项天气或任务约束')
        route.budget_report=report;route.arrival_seconds=times
        route.temporal_explanation=dict(expected_risk=score,contributions=values,shares={k:v/score if score else 0 for k,v in values.items()},
            segments=segments,highest_risk_segment=max(segments,key=lambda x:x['expected_risk']) if segments else None)
        return route


@dataclass
class Label:
    node:tuple
    heading:float|None
    time:float
    energy:float
    cost:float
    mask:int
    parent:object=None
    active:bool=True


def budget_route(weather,start,goal,corridor=None,initial_heading=None):
    options=weather.options;grid=weather.initial;start,goal=tuple(start),tuple(goal)
    for node in (start,goal):
        if not grid.contains(node) or node in grid.blocked:raise NoRouteError('起终点不在可用网格内')
    precipitation=getattr(weather,'precipitation',None)
    if getattr(precipitation,'interval_constant',False):
        from src.models.precipitation import precipitation_interval
        beginning=weather.time_offset_s if options.time_aware else 0.
        ending=beginning+options.max_duration_s if options.time_aware else 0.
        if precipitation_interval(beginning)==precipitation_interval(ending):
            # A necessary endpoint condition, valid throughout every permitted
            # arrival time. This changes search cost, not the feasibility set.
            for label,node in [('起点',start),('终点',goal)]:
                nominal,samples,_=precipitation.point(node,beginning)
                if nominal>weather.profile['rain_safe_mm_h'] or np.mean(samples>weather.profile['rain_safe_mm_h'])>options.budget+1e-12:
                    raise NoRouteError(f'{label}在允许任务时段内的降水条件超过整程预算或机型限制')
    if start==goal:
        route=weather.evaluate([start],initial_heading)
        if not route.feasible:
            raise NoRouteError('起点未满足整程风险预算、单项天气或任务约束')
        return route
    serial=count();first=Label(start,initial_heading,0.,0.,0.,0);queue=[(0.,next(serial),first)];states={};expanded=0;truncated=False
    max_fail=math.floor(options.budget*options.samples+1e-9)
    max_speed=weather.profile['cruise_speed_mps']
    incumbent=None
    # Warm starts provide a feasible bound, but are checked under the same timed,
    # whole-route budget as searched labels; they cannot bypass the constraint.
    from src.planner.astar import astar
    for mode in ('shortest','robust'):
        try:
            seed=astar(grid,start,goal,weather.profile,weather.weights,mode=mode,enforce_physical_limits=True)
            if corridor is not None and any(n not in corridor for n in seed.nodes):continue
            checked=weather.evaluate(seed.nodes,initial_heading)
            if checked.feasible and (incumbent is None or checked.duration_s+2*checked.energy_wh<incumbent.duration_s+2*incumbent.energy_wh):incumbent=checked
        except NoRouteError:pass
    while queue and expanded<options.max_expansions:
        priority,_,label=heapq.heappop(queue)
        if not label.active:continue
        if incumbent is not None and priority>=incumbent.duration_s+2*incumbent.energy_wh:
            incumbent.budget_report.update(expansions=expanded,search_truncated=True,
                search_kind='feasible incumbent accepted by bounded weighted search')
            return incumbent
        expanded+=1
        if label.node==goal:
            nodes=[];cursor=label
            while cursor is not None:nodes.append(cursor.node);cursor=cursor.parent
            route=weather.evaluate(nodes[::-1],initial_heading);route.budget_report.update(expansions=expanded,search_truncated=truncated)
            if route.feasible:
                if incumbent is not None and incumbent.duration_s+2*incumbent.energy_wh<route.duration_s+2*route.energy_wh:route=incumbent
                route.budget_report.update(expansions=expanded,search_truncated=truncated,search_kind='bounded scenario-label search with weighted heuristic')
                return route
            continue
        r,c=label.node
        ancestors=set();cursor=label
        while cursor is not None:ancestors.add(cursor.node);cursor=cursor.parent
        for dr,dc in ((-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)):
            nxt=(r+dr,c+dc)
            if nxt in ancestors:continue
            if not grid.contains(nxt) or nxt in grid.blocked or (corridor is not None and nxt not in corridor):continue
            if dr and dc and ((r+dr,c) in grid.blocked or (r,c+dc) in grid.blocked):continue
            if turn_angle(label.heading,bearing(label.node,nxt))>options.max_turn_deg+1e-9:continue
            edge=weather.edge(label.node,nxt,label.time,label.heading)
            mask=label.mask|edge['mask'];arrival=label.time+edge['duration'];energy=label.energy+edge['energy']
            if edge['physical'] or mask.bit_count()>max_fail or arrival>options.max_duration_s or energy>options.max_energy_wh:continue
            cost=arrival+2*energy
            if incumbent is not None and cost>=incumbent.duration_s+2*incumbent.energy_wh:continue
            key=(nxt,edge['heading'],int(arrival//60) if options.time_aware else 0)
            existing=states.setdefault(key,[])
            if any(x.active and x.cost<=cost and x.time<=arrival and x.energy<=energy and (x.mask|mask)==mask for x in existing):continue
            new=Label(nxt,edge['heading'],arrival,energy,cost,mask,label)
            for x in existing:
                if cost<=x.cost and arrival<=x.time and energy<=x.energy and (mask|x.mask)==x.mask:x.active=False
            existing[:]=[x for x in existing if x.active];existing.append(new)
            if len(existing)>options.labels_per_state:
                worst=max(existing,key=lambda x:(x.cost,x.mask.bit_count()));worst.active=False;existing.remove(worst);truncated=True
            if new.active:
                heuristic=1.5*math.dist(nxt,goal)*grid.cell_size_m/max_speed
                heapq.heappush(queue,(cost+heuristic,next(serial),new))
    if incumbent is not None:
        incumbent.budget_report.update(expansions=expanded,search_truncated=bool(queue) or truncated,search_kind='feasible warm start with bounded scenario-label search')
        return incumbent
    reason='达到搜索计算上限' if queue else '当前约束下没有找到可行路线'
    raise NoRouteError(f'{reason}：预算 {options.budget:.0%}，已搜索 {expanded} 个状态')


def stable_update(weather,old_nodes,switch_cost_s=30.,minimum_gain=.05,initial_heading=None):
    old=weather.evaluate(old_nodes,initial_heading);old_cost=old.duration_s+2*old.energy_wh
    start,goal=old_nodes[0],old_nodes[-1]
    corridor={(r+dr,c+dc) for r,c in old_nodes for dr in range(-2,3) for dc in range(-2,3)}
    candidates=[];errors=[]
    for name,allowed in [('local',corridor),('global',None)]:
        try:
            route=budget_route(weather,start,goal,allowed,initial_heading)
            changed=sum(node not in set(old_nodes) for node in route.nodes)/max(len(route.nodes),1)
            cost=route.duration_s+2*route.energy_wh+switch_cost_s+60*changed
            candidates.append((cost,name,route,changed))
        except NoRouteError as exc:errors.append(str(exc))
    best=min(candidates,key=lambda x:x[0]) if candidates else None
    required=max(switch_cost_s,old_cost*minimum_gain)
    if old.feasible and (best is None or old_cost-best[0]<required):
        chosen=old;action='keep';reason='原路线满足预算，调整收益不足以抵消切换代价'
    elif best:
        _,action,chosen,_=best;reason='原路线超出约束，采用可行替代路线' if not old.feasible else '净收益超过调整门槛'
    else:
        chosen=None;action='no_feasible';reason='剩余路线与替代路线均未满足任务约束'
    return chosen,dict(action=action,reason=reason,previous_exceedance=old.budget_report['scenario_exceedance'],
        selected_exceedance=chosen.budget_report['scenario_exceedance'] if chosen else None,
        previous_duration_s=old.duration_s,selected_duration_s=chosen.duration_s if chosen else None,
        switch_cost_s=switch_cost_s,minimum_gain_s=required,
        candidates=[dict(kind=name,duration_s=r.duration_s,scenario_exceedance=r.budget_report['scenario_exceedance'],
                         adjusted_cost_s=cost,changed_fraction=change) for cost,name,r,change in candidates],errors=errors)
