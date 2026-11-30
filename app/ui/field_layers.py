"""Analysis-workbench fields using the same sampling service as the 3D map."""
from copy import deepcopy
import numpy as np
import pandas as pd
from api.adapters.core_adapter import configs, risk_field_payload, MISSIONS
from api.adapters.budget_service import weather_engine, scenario_field

COLORS=[[0,'rgb(35,183,155)'],[.5,'rgb(246,186,81)'],[1,'rgb(239,104,83)']]
# key, display multiplier, color ceiling, valid raw maximum, unit, decimals
SPECS={
    '单点超限比例':('scenario_exceedance',100,100,1,'%',2),
    '航程时段降水概率':('rain_probability',100,100,1,'%',2),
    '风险评分':('risk',1,1,1,'',3),
    '不确定性':('uncertainty',1,.25,.5,'',3),
    '风速':('wind_speed',1,15,np.inf,' m/s',2),
    '阵风':('gust',1,20,np.inf,' m/s',2),
    '降水':('rain',1,10,np.inf,' mm/h',2),
    '能见度':('visibility',.001,10,np.inf,' km',2),
}
ALIASES={'超限情景占比':'单点超限比例','航程小时降水概率':'航程时段降水概率'}

def field_payload(state,heading):
    cache=state.setdefault('surface_cache',{})
    key=('unified_fields_v1',id(state['grid']),heading)
    if key in cache:return cache[key]
    update=state.get('update_payload')
    if update:
        payload=deepcopy(update['risk_field'])
        if heading!=payload['heading_deg']:
            record=MISSIONS.get(state['result']['mission_id'],{})
            engine=record.get('stable_engine')
            if engine is None:raise ValueError('请重新评估剩余路线后调整参考航向。')
            payload=scenario_field(payload,engine,heading)
    else:
        cfg=configs()[0]
        payload=risk_field_payload(state['grid'],state['profile'],cfg['risk']['weights'],cfg['risk']['critical'],heading)
        if state['request'].budget_enabled:
            engine=weather_engine(state['request'],state['grid'],state['profile'],cfg['risk']['weights'])
            payload=scenario_field(payload,engine,heading)
    cache[key]=payload
    return payload

def layer_values(payload,layer):
    layer=ALIASES.get(layer,layer)
    key,multiplier,ceiling,valid_max,unit,digits=SPECS[layer]
    values=np.full((payload['rows'],payload['cols']),np.nan)
    for cell in payload['cells']:
        value=cell.get(key)
        if isinstance(value,(int,float)) and np.isfinite(value) and 0<=value<=valid_max:
            values[cell['row'],cell['col']]=value*multiplier
    valid=values[np.isfinite(values)]
    summary='暂无有效数据'
    if len(valid):
        summary=f'范围 {valid.min():.{digits}f}{unit}～{valid.max():.{digits}f}{unit}'
        if np.isnan(values).any():summary+=f' · {np.isnan(values).sum()}点无数据'
        if (valid>ceiling).any():summary+=f' · {(valid>ceiling).sum()}点超过色标上限'
    suffix='%' if unit=='%' else unit
    ticks=[f'0{suffix}',f'{ceiling/2:g}{suffix}',f'{"≥" if valid_max*multiplier>ceiling else ""}{ceiling:g}{suffix}']
    return values,summary,dict(ceiling=ceiling,ticks=ticks,unit=unit,digits=digits)

def layer_description(payload,layer):
    layer=ALIASES.get(layer,layer);heading=payload['heading_deg']
    texts={
        '单点超限比例':f'各位置在当前气象时刻、{heading:g}°参考航向下，任一气象条件超限的情景占比。色标固定0～100%，不随整程预算变化。整程预算按实际航向和抵达时间统计沿途情景并集，同一情景多处超限只计一次。',
        '航程时段降水概率':'当前航程所在小时累计区间内，各位置发生降水（含雨、阵雨和雪）的预测概率；色标0～100%。',
        '风险评分':f'五项气象因素加权后的单点平均风险评分，范围0～1，参考航向{heading:g}°。各航线按对应模型、实际航向和沿途位置汇总。',
        '不确定性':f'单点风险评分的标准差，与风险评分使用同一组采样，参考航向{heading:g}°。色标0～0.25；大于0.25使用最深红色，真实数值保留在范围和悬停信息中。',
        '风速':'当前时刻、飞行高度的预测平均风速；启用地形修正时显示修正值。色标0～15 m/s；超过15 m/s使用最深红色，实际数值保留。',
        '阵风':'当前时刻、飞行高度的预测阵风，色标0～20 m/s，超过上限保留实际数值。',
        '降水':'当前航程时段的名义累计降水量，色标0～10 mm/h。超过上限保留实际数值。',
        '能见度':'当前气象输入的能见度，以km显示；颜色从低能见度的红色过渡到高能见度的绿色。',
    }
    text=texts[layer]
    if layer in {'风险评分','不确定性'}:
        basis='联合情景' if payload.get('risk_basis')=='joint_scenarios' else '快照采样'
        text+=f" 采样来源：{payload.get('risk_samples','—')}个{basis}。"
    if layer in {'航程时段降水概率','降水'} and payload.get('rain_window_start'):
        times=[pd.Timestamp(payload[k]).tz_convert('Asia/Shanghai').strftime('%m/%d %H:%M') for k in ['rain_window_start','rain_window_end']]
        text+=f' 累计时段：{times[0]}～{times[1]}（北京时间）。'
    return text+' 灰色表示无数据。'
