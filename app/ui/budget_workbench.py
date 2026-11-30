"""AeroWeather task workspace backed by the same services as the 3D client."""
import json
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from api.schemas import MissionRequest,MissionOptimizationRequest,StableUpdateRequest
from api.adapters.core_adapter import plan_mission,MISSIONS,weather_timeline,optimize_mission,configs
from api.adapters.budget_service import refresh_budget
from app.ui.theme import ROUTE_COLORS,plotly_layout
from app.ui.field_layers import field_payload,layer_values,layer_description,COLORS,ALIASES

NAMES={'budget':'风险预算','direct':'直飞对照','shortest':'最短路径','weather':'气象优化','robust':'稳健规划','updated':'更新路线'}
STATE='budget_workspace'


def generate(request):
    with st.spinner('计算任务航线…'):
        result=plan_mission(request)
    record=MISSIONS[result['mission_id']]
    state=dict(request=request,result=result,grid=record['grid'],routes=dict(record['routes']),profile=record['profile'],
               decision=None,history=[],surface_cache={},optimization=None)
    st.session_state[STATE]=state
    st.session_state.task=dict(height=request.altitude_m,hour=request.hour,start=tuple(result['start']),goal=tuple(result['goal']),
                               profile=request.uav_profile,risk_weight=request.risk_weight,uncertainty_weight=request.uncertainty_weight,
                               optimized=request.optimized,spatial_weather=request.spatial_weather,
                               decision_time=request.decision_time.isoformat() if request.decision_time else None)
    state['shared_task'] = dict(st.session_state.task)
    st.session_state.storm = False
    st.session_state.pop('dynamic_result', None)
    return state


def scenario_surface(state,heading):
    return layer_values(field_payload(state,heading),'单点超限比例')[0]/100


def field_chart(state,layer,heading,shown):
    grid=state['grid'];km=grid.cell_size_m/1000
    layer=ALIASES.get(layer,layer)
    values,_,spec=layer_values(field_payload(state,heading),layer)
    ceiling=spec['ceiling']
    fig=go.Figure(go.Heatmap(z=values,x=np.arange(grid.shape[1])*km,y=np.arange(grid.shape[0])*km,
        name=layer,colorscale=COLORS,reversescale=layer=='能见度',colorbar=dict(title=layer,tickvals=[0,ceiling/2,ceiling],ticktext=spec['ticks']),
        zmin=0,zmax=ceiling,hoverongaps=False,
        hovertemplate='东向 %{x:.1f} km · 北向 %{y:.1f} km<br>'+layer+' %{z:.'+str(spec['digits'])+'f}'+spec['unit']+'<extra></extra>'))
    if np.isnan(values).any():
        fig.add_trace(go.Heatmap(z=np.where(np.isnan(values),1,np.nan),x=np.arange(grid.shape[1])*km,y=np.arange(grid.shape[0])*km,
            colorscale=[[0,'#80919d'],[1,'#80919d']],showscale=False,hoverongaps=False,hovertemplate='无数据<extra></extra>'))
    for name in shown:
        route=state['routes'].get(name)
        if route is None:continue
        times=getattr(route,'arrival_seconds',[None]*len(route.nodes))
        text=[f'{NAMES.get(name,name)} · 节点 {i+1}'+(f' · 抵达 +{t/60:.1f} 分钟' if t is not None else '') for i,t in enumerate(times)]
        fig.add_trace(go.Scatter(x=[p[1]*km for p in route.nodes],y=[p[0]*km for p in route.nodes],
            name=NAMES.get(name,name),mode='lines',line=dict(color=ROUTE_COLORS.get(name,'#ffcf86'),
            width=5 if name in {'budget','updated'} else 2,dash='solid' if route.feasible else 'dash'),text=text,hovertemplate='%{text}<extra></extra>'))
    for node,label,color in [(state['result']['start'],'起点','#54d2b2'),(state['result']['goal'],'终点','#edc280')]:
        fig.add_trace(go.Scatter(x=[node[1]*km],y=[node[0]*km],mode='markers+text',name=label,text=[label],textposition='top center',
                                marker=dict(size=13,color=color,line=dict(color='white',width=2))))
    fig.update_layout(**plotly_layout(None,690 if st.session_state.get("presentation_mode") else 530,margin=dict(l=25,r=25,t=35,b=35),xaxis_title='东向距离（km）',yaxis_title='北向距离（km）',
                                    yaxis=dict(scaleanchor='x'),legend=dict(orientation='h',y=1.08,x=0)))
    return fig


def render_workspace(mode):
    api_mode='REAL_HISTORICAL' if mode=='LOCALIZED_EXPERIMENTAL' else mode
    task=st.session_state.get('task',{})
    state=st.session_state.get(STATE)
    if state is None or state['request'].mode!=api_mode or state.get('ui_mode',state['request'].mode)!=mode or task != state.get('shared_task', task):
        try:
            values = state['request'].model_dump() if state else dict(budget_enabled=True, scenario_model='trajectory', spatial_weather=api_mode!='DEMO_SYNTHETIC')
            values.update(mode=api_mode, altitude_m=task.get('height',80), hour=task.get('hour',0),
                          uav_profile=task.get('profile','demo_quad'), risk_weight=task.get('risk_weight',6.),
                          uncertainty_weight=task.get('uncertainty_weight',4.), optimized=task.get('optimized',True),
                          decision_time=task.get('decision_time') if api_mode=='REAL_HISTORICAL' else None)
            if api_mode != 'REAL_HISTORICAL' and values['hour']>47:values['hour']=0
            if mode=='LOCALIZED_EXPERIMENTAL':values['spatial_weather']=True
            for name in ('start','goal'):
                if name in task:
                    limit=24 if api_mode=='DEMO_SYNTHETIC' else 20
                    values[name]={'row':min(task[name][0],limit),'col':min(task[name][1],limit)}
            state=generate(MissionRequest.model_validate(values))
            state['ui_mode']=mode
        except Exception as exc:
            if api_mode=='LIVE_FORECAST':
                from app.common import weather_connection_error
                weather_connection_error(exc)
            else:st.error(str(exc))
            return
    request=state['request'];grid=state['grid']
    revision=st.session_state.get('budget_form_revision',0)
    with st.expander('任务设置 · 时间、机型与风险预算',expanded=False):
        with st.form(f'budget_task_{api_mode}_{revision}'):
            a,b,c,d=st.columns(4)
            if api_mode=='DEMO_SYNTHETIC':
                hour=a.number_input('模拟时间偏移（小时）',0,47,request.hour)
                date=None;clock=None
            else:
                frames=weather_timeline(api_mode)['frames']
                current=next((f for f in frames if f['hour']==request.hour),frames[0])
                stamp=pd.Timestamp(current['valid_time']).tz_convert('Asia/Shanghai')
                date=a.date_input('任务日期（北京时间）',stamp.date(),min_value=pd.Timestamp(frames[0]['valid_time']).tz_convert('Asia/Shanghai').date(),
                                  max_value=pd.Timestamp(frames[-1]['valid_time']).tz_convert('Asia/Shanghai').date())
                clock=b.selectbox('起飞小时',list(range(24)),index=stamp.hour,format_func=lambda h:f'{h:02d}:00')
                hour=request.hour
            altitude=c.selectbox('飞行高度（米）',[60,80,100,120],index=[60,80,100,120].index(request.altitude_m))
            profiles=['demo_quad','demo_inspection','mavic3e_inspection']
            profile=d.selectbox('任务机型',profiles,index=profiles.index(request.uav_profile),format_func=lambda p:configs()[1][p]['name'])
            a,b,c=st.columns([1.3,1,1])
            budget=a.slider('整程超限情景预算（%）',0,50,round(request.risk_budget*100),1)
            duration=b.number_input('最长航时（分钟）',5.0,120.0,float(request.max_duration_minutes),step=.5)
            energy=c.number_input('可用能量（Wh）',5.0,2000.0,float(request.max_energy_wh),step=.1)
            a,b,c=st.columns(3)
            enabled=a.checkbox('启用风险预算规划',value=request.budget_enabled)
            timed=b.checkbox('按预计到达时刻读取天气',value=request.time_aware)
            spatial=c.checkbox('地形修正估计',value=request.spatial_weather,disabled=api_mode=='DEMO_SYNTHETIC' or mode=='LOCALIZED_EXPERIMENTAL')
            a,b=st.columns(2)
            scenario_model=a.selectbox('气象误差模型',['trajectory','conditional'],index=0 if request.scenario_model=='trajectory' else 1,format_func=lambda s:'时空相关误差' if s=='trajectory' else '共同扰动（对照）')
            observation_assist=b.checkbox('使用起飞前站点能见度观测',value=request.observation_assist)
            precipitation_model=st.selectbox('降水模型',['hurdle','additive'],index=0 if request.precipitation_model=='hurdle' else 1,format_func=lambda s:'降水发生与雨量' if s=='hurdle' else '连续降水残差（对照）')
            with st.expander('端点与转向约束'):
                columns=st.columns(5);limit=24 if api_mode=='DEMO_SYNTHETIC' else 20
                endpoints=state['result']['start']+state['result']['goal']
                numbers=[columns[i].number_input(label,0,limit,int(endpoints[i])) for i,label in enumerate(['起点行','起点列','终点行','终点列'])]
                turn=columns[4].selectbox('单次最大转向',[45,90,135,180],index=[45,90,135,180].index(request.max_turn_deg),format_func=lambda n:f'{n}°')
            submitted=st.form_submit_button('生成任务方案',type='primary',width='stretch')
        if submitted:
            try:
                if date is not None:
                    wanted=pd.Timestamp(f'{date} {clock:02d}:00',tz='Asia/Shanghai').tz_convert('UTC')
                    frame=next((f for f in frames if pd.Timestamp(f['valid_time'])==wanted),None)
                    if frame is None:raise ValueError('该时刻不在当前资料范围内，请选择其他小时。当前仍显示上次生成的任务。')
                    hour=frame['hour']
                state=generate(MissionRequest(mode=api_mode,altitude_m=altitude,hour=hour,budget_enabled=enabled,risk_budget=budget/100,
                    risk_weight=request.risk_weight,uncertainty_weight=request.uncertainty_weight,optimized=request.optimized,
                    max_duration_minutes=duration,max_energy_wh=energy,time_aware=timed,spatial_weather=spatial,uav_profile=profile,max_turn_deg=turn,scenario_model=scenario_model,observation_assist=observation_assist,precipitation_model=precipitation_model,
                    start={'row':numbers[0],'col':numbers[1]},goal={'row':numbers[2],'col':numbers[3]}))
                request=state['request'];grid=state['grid']
                state['ui_mode']=mode
                st.session_state.budget_form_revision=revision+1
                st.rerun()
            except Exception as exc:st.error(str(exc))
    from urllib.parse import urlencode
    a,b=st.columns(2)
    if a.button('应用 DJI Mavic 3E 园区巡检转场任务',width='stretch'):
        try:
            state=generate(MissionRequest.model_validate({**request.model_dump(),'decision_time':None,'uav_profile':'mavic3e_inspection','start':{'row':6,'col':6},'goal':{'row':14,'col':14},'max_duration_minutes':31.5,'max_energy_wh':53.9,'risk_budget':.1,'scenario_model':'trajectory','precipitation_model':'hurdle','observation_assist':True,'budget_enabled':True}))
            state['ui_mode']=mode
            st.session_state.budget_form_revision=revision+1;st.rerun()
        except Exception as exc:st.error(str(exc))
    b.link_button('在三维中打开任务配置', 'http://127.0.0.1:5174/?'+urlencode(dict(**({'decision_time':request.decision_time.isoformat()} if request.decision_time else {}),mode=request.mode,hour=request.hour,altitude=request.altitude_m,spatial='local' if request.spatial_weather else 'regional',budget=request.risk_budget,policy='budget' if request.budget_enabled else 'weighted',timed='1' if request.time_aware else '0',duration=request.max_duration_minutes,energy=request.max_energy_wh,turn=request.max_turn_deg,profile=request.uav_profile,scenarios=request.scenario_model,rain_model=request.precipitation_model,observations='1' if request.observation_assist else '0',start_r=state['result']['start'][0],start_c=state['result']['start'][1],goal_r=state['result']['goal'][0],goal_c=state['result']['goal'][1])))
    if request.uav_profile=='mavic3e_inspection':st.caption('DJI Mavic 3E · 77 Wh 电池 · 30% 余量 · 任务上限 31.5 分钟 / 53.9 Wh；能耗采用额定电量与续航推算。')
    if request.scenario_model != 'trajectory' or request.precipitation_model != 'hurdle':
        st.caption('三维工作台使用时空相关误差和降水发生与雨量模型；当前页使用所选对照模型。')
    active_metadata=state.get('update_payload',{}).get('metadata',state['result']['metadata'])
    if api_mode=='LIVE_FORECAST':
        stamp=pd.Timestamp(active_metadata['retrieved_at']).tz_convert('Asia/Shanghai')
        st.caption(f'预报获取时间：{stamp:%m/%d %H:%M}（北京时间）'+(' · 接口暂未更新，沿用最近一次完整预报' if active_metadata.get('forecast_status')=='cached_after_error' else ''))
    obs=active_metadata.get('observation')
    if obs:st.caption(f"{obs['station']} 站点能见度 {obs['value']/1000:.1f} km · 观测时间早于任务决策 {obs['age_minutes']:.0f} 分钟")
    active=state['routes'].get('updated') if state['decision'] is not None else state['routes'].get('budget' if request.budget_enabled else 'robust')
    report=getattr(active,'budget_report',{}) if active else {}
    rate=report.get('scenario_exceedance')
    cols=st.columns(4)
    cols[0].metric('整程超限比例',f'{rate:.1%}' if rate is not None else '—',f'预算 {request.risk_budget:.0%}',delta_color='off')
    cols[1].metric('任务状态','满足预算' if report.get('meets_budget') else '航线已生成' if active and active.feasible else '无可行航线')
    cols[2].metric('预计航时',f'{active.duration_s/60:.1f} 分钟' if active else '—')
    cols[3].metric('预计能耗',f'{active.energy_wh:.1f} Wh' if active else '—')
    if active is None and request.budget_enabled:
        reason=state['result']['failures'].get('budget','当前更新后没有满足约束的路线。')
        st.info(reason.split('，已搜索')[0]+'。可在“时间与高度选择”中比较其他任务方案。' if api_mode=='REAL_HISTORICAL' else reason.split('，已搜索')[0]+'。请在“任务设置”中调整起飞时间、高度或端点。')
    left,right=st.columns([3,1],gap='large')
    with right:
        st.markdown('**气象与航线图层**')
        layers=['风险评分','不确定性','风速','阵风','降水','能见度']
        if request.budget_enabled:layers.insert(0,'单点超限比例')
        if request.budget_enabled and request.scenario_model=='trajectory' and request.precipitation_model=='hurdle' and request.mode!='DEMO_SYNTHETIC':layers.insert(1,'航程时段降水概率')
        layer=st.selectbox('显示变量',layers)
        heading=st.slider('场图参考航向（度）',0,359,45)
        try:
            payload=field_payload(state,heading)
            st.caption(layer_values(payload,layer)[1])
            with st.expander('图层说明',expanded=False):st.write(layer_description(payload,layer))
        except ValueError:pass
        shown=st.multiselect('显示路线',list(state['routes']),default=[k for k in ['budget','updated','shortest'] if k in state['routes']],format_func=lambda n:NAMES.get(n,n))
        if report:
            st.markdown('**预算使用量**');st.progress(min(1.,max(0.,rate/max(request.risk_budget,.001))))
            st.caption(f"{report.get('failed_scenarios',0)} / {report.get('samples',256)} 个情景出现至少一处超限")
            factors=pd.DataFrame([{'因素':{'wind':'风速','crosswind':'侧风','gust':'阵风','rain':'降水','visibility':'能见度'}[k],'超限比例':v} for k,v in report.get('factor_exceedance',{}).items()])
            st.dataframe(factors,hide_index=True,width='stretch',column_config={'超限比例':st.column_config.ProgressColumn(min_value=0,max_value=1,format='percent')})
        valid=getattr(grid,'valid_time',None)
        st.caption('当前气象：'+(pd.Timestamp(valid).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M 北京时间') if valid is not None else f'模拟 T+{request.hour} h'))
    with left:
        try:
            st.plotly_chart(field_chart(state,layer,heading,shown),width='stretch')
        except ValueError as exc:
            st.info(f'当前资料不足以计算所选图层，请调整任务时间或选择其他气象变量。{exc}')
    comparison,segments,stability,choices=st.tabs(['方案对照','沿途风险与到达时间','稳定重规划','时间与高度选择'])
    with comparison:
        rows=[]
        for name,route in state['routes'].items():
            r=getattr(route,'budget_report',{})
            rows.append({'方案':NAMES.get(name,name),'路径可行':route.feasible,'满足预算':r.get('meets_budget'),
                         '超限情景 %':r.get('scenario_exceedance')*100 if r.get('scenario_exceedance') is not None else None,'航程 km':route.distance_m/1000,'航时 min':route.duration_s/60,
                         '能耗 Wh':route.energy_wh,'期望风险':route.expected_risk})
        st.dataframe(pd.DataFrame(rows),hide_index=True,width='stretch',column_config={'超限情景 %':st.column_config.NumberColumn(format='%.1f%%'),'航程 km':st.column_config.NumberColumn(format='%.2f'),'航时 min':st.column_config.NumberColumn(format='%.1f'),'能耗 Wh':st.column_config.NumberColumn(format='%.1f'),'期望风险':st.column_config.NumberColumn(format='%.3f')})
        st.download_button('导出当前任务与预算报告',json.dumps({'original_task':state['result'],'active_update':state.get('update_payload'),'decision_history':state['history']},ensure_ascii=False,indent=2),file_name='aeroweather-budget-mission.json',mime='application/json')
    with segments:
        data=getattr(active,'temporal_explanation',{}).get('segments',[]) if active else []
        if data:
            fig=go.Figure(go.Scatter(x=[s['arrival_s']/60 for s in data],y=[s['scenario_exceedance']*100 for s in data],mode='lines+markers',name='累计超限情景',line=dict(color='#f0c57d',width=3)))
            fig.add_hline(y=request.risk_budget*100,line_dash='dash',line_color='#54d2b2',annotation_text='任务预算')
            fig.update_layout(**plotly_layout(None,300,xaxis_title='预计飞行时间（分钟）',yaxis_title='整程累计超限情景（%）'))
            st.plotly_chart(fig,width='stretch')
            st.dataframe(pd.DataFrame([{'航段':s['index']+1,'预计抵达 min':s['arrival_s']/60,'累计超限情景':s['scenario_exceedance'],
                                       '侧风 m/s':s['crosswind_mps'],'阵风 m/s':s['gust_mps'],'主要因素':{'wind':'风速','crosswind':'侧风','gust':'阵风','rain':'降水','visibility':'能见度'}.get(s['dominant_factor'],s['dominant_factor'])} for s in data]),hide_index=True,width='stretch')
        else:st.info('风险预算路线生成后，可逐段查看到达时间与累计超限情景。')
    with stability:
        with st.form('stable_update_form'):
            a,b,c=st.columns(3)
            progress=a.slider('任务执行进度（%）',0,95,0,5)
            switch=b.slider('路线调整代价（秒）',0,120,30,10)
            advance=c.selectbox('相对初始任务推进（小时）',[0,1,2],disabled=api_mode=='LIVE_FORECAST')
            event=st.checkbox('模拟阵风事件',disabled=api_mode!='DEMO_SYNTHETIC')
            update=st.form_submit_button('评估剩余路线并选择调整方式',disabled=not state['result']['routes'].get('budget'),type='primary')
        if update:
            try:
                with st.spinner('计算剩余航线…'):
                    result=refresh_budget(StableUpdateRequest(mission_id=state['result']['mission_id'],current_fraction=progress/100,
                        weather_hour=request.hour+advance if api_mode!='LIVE_FORECAST' else None,event=event,switch_cost_s=switch))
                record=MISSIONS[state['result']['mission_id']]
                state['decision']=result['decision'];state['history']=result['history'];state['surface_cache']={};state['update_payload']=result
                state['grid']=record['stable_grid'];state['routes'].pop('updated',None)
                if result['route']:state['routes']['updated']=record['stable_active']
                st.rerun()
            except Exception as exc:st.error(str(exc))
        if state['decision']:
            decision=state['decision'];labels={'keep':'保持原路线','local':'局部调整','global':'重新规划','no_feasible':'需要调整任务'}
            st.subheader(labels[decision['action']]);st.write(decision['reason'])
            st.dataframe(pd.DataFrame([{'调整方式':labels[d['action']],'更新前超限 %':d['previous_exceedance']*100,'更新后超限 %':d['selected_exceedance']*100 if d['selected_exceedance'] is not None else None,'原航时 min':d['previous_duration_s']/60,'更新后航时 min':d['selected_duration_s']/60 if d['selected_duration_s'] is not None else None} for d in state['history']]),hide_index=True,width='stretch',column_config={name:st.column_config.NumberColumn(format='%.1f') for name in ['更新前超限 %','更新后超限 %','原航时 min','更新后航时 min']})
    with choices:
        with st.form('budget_options'):
            a,b=st.columns(2);alts=a.multiselect('候选高度',[60,80,100,120],default=[60,80]);horizon=b.selectbox('候选时间范围（小时）',[1,2,3,6])
            search=st.form_submit_button('比较候选任务方案',disabled=api_mode!='REAL_HISTORICAL')
        if search and not alts:
            state['optimization'] = None
            st.info('请选择至少一个候选高度。')
        if search and alts:
            policy=request.model_dump(include=set(['precipitation_model','scenario_model','observation_assist','budget_enabled','risk_budget','scenario_samples','time_aware','max_duration_minutes','max_energy_wh','max_turn_deg','spatial_weather','uav_profile','start','goal']))
            with st.spinner('计算时间与高度组合…'):
                state['optimization']=optimize_mission(MissionOptimizationRequest(**policy,start_hour=request.hour,horizon_hours=horizon,altitudes_m=alts,
                    route_risk_weight=request.risk_weight,route_uncertainty_weight=request.uncertainty_weight))
        result=state.get('optimization')
        if result:
            st.dataframe(pd.DataFrame([{'时间偏移 h':c['hour'],'高度 m':c['altitude_m'],'可行':c['feasible'],'综合代价':c['score'],'超限情景 %':c.get('scenario_exceedance',0)*100 if c['feasible'] else None,'航时 min':c.get('duration_s',0)/60 if c['feasible'] else None,'说明':c.get('reason','')} for c in result['candidates']]),hide_index=True,width='stretch',column_config={'综合代价':st.column_config.NumberColumn(format='%.3f'),'超限情景 %':st.column_config.NumberColumn(format='%.1f%%'),'航时 min':st.column_config.NumberColumn(format='%.1f')})
            if result['best'] and st.button('应用推荐任务',type='primary'):
                best=result['best'];state=generate(MissionRequest.model_validate({**request.model_dump(),'hour':best['hour'],'altitude_m':best['altitude_m'],
                    'decision_time':result['decision_time']}))
                state['ui_mode']=mode
                st.session_state.budget_form_revision=revision+1;st.rerun()
    with st.expander('数据来源与计算方法'):
        st.write('气象资料：'+{'REAL_HISTORICAL':'Open-Meteo 历史预报','LIVE_FORECAST':'Open-Meteo 实时预报','DEMO_SYNTHETIC':'预设模拟天气'}[api_mode])
        st.write(f'飞行高度：{request.altitude_m} 米；误差情景数：{request.scenario_samples}；整程风险预算：{request.risk_budget:.0%}。')
        st.caption('历史模式使用固定 +24 h 预报。整程预算统计沿途气象超限情景的并集，同一情景多处超限只计一次。启用到达时刻天气后，风场按预计抵达时刻读取；降水按小时累计区间读取。每条航线保持固定高度。')
