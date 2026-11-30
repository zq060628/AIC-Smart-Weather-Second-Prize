"""Calibrated precipitation occurrence, positive intensity and empirical copula.

The zero atom is sampled explicitly. No rainfall threshold is changed, and no
positive sampled amount is removed by a numerical or physical rain cutoff.
"""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import re
import joblib
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
ARTIFACT=ROOT/'outputs/rain/models/precipitation_hurdle.joblib'
FEATURES=['rain','rain_lag1','rain_lag2','humidity','temperature','hour_sin','hour_cos','month_sin','month_cos']

def features(values,time,lag1,lag2):
    stamp=pd.Timestamp(time);rain=np.asarray(values['rain']).reshape(-1)
    n=len(rain)
    return np.column_stack([rain,np.asarray(lag1).reshape(-1),np.asarray(lag2).reshape(-1),
        np.asarray(values['humidity']).reshape(-1),np.asarray(values['temperature']).reshape(-1),
        *[np.full(n,v) for v in [np.sin(2*np.pi*stamp.hour/24),np.cos(2*np.pi*stamp.hour/24),
                                np.sin(2*np.pi*stamp.month/12),np.cos(2*np.pi*stamp.month/12)]]])

def frame_features(frame):
    data=frame.sort_values(['point_id','time']).copy()
    for lag in [1,2]:
        shifted=data.groupby('point_id').rain.shift(lag)
        gap=data.time-data.groupby('point_id').time.shift(lag)
        data[f'rain_lag{lag}']=shifted.where(gap.eq(pd.Timedelta(hours=lag)),data.rain)
    time=pd.to_datetime(data.time,utc=True)
    data['hour_sin']=np.sin(2*np.pi*time.dt.hour/24);data['hour_cos']=np.cos(2*np.pi*time.dt.hour/24)
    data['month_sin']=np.sin(2*np.pi*time.dt.month/12);data['month_cos']=np.cos(2*np.pi*time.dt.month/12)
    return data,data[FEATURES].to_numpy(float)

@dataclass
class RainHurdle:
    occurrence:object
    calibration:object
    intensity:object
    positive_log_errors:np.ndarray
    metadata:dict

    def predict(self,x):
        raw=np.clip(self.occurrence.predict_proba(x)[:,1],1e-6,1-1e-6)
        logit=np.log(raw/(1-raw)).reshape(-1,1)
        probability=self.calibration.predict_proba(logit)[:,1]
        amount=np.exp(self.intensity.predict(x))
        return probability,np.maximum(amount,np.finfo(float).tiny)

def copula_uniforms(amount_blocks):
    """Ranks retain empirical wet-field dependence; dry ties share a block key."""
    n=len(amount_blocks);tie=np.random.default_rng(2026).permutation(n)
    result=np.empty_like(amount_blocks,dtype=float)
    for index in np.ndindex(amount_blocks.shape[1:]):
        value=amount_blocks[(slice(None),)+index]
        order=np.lexsort((tie,value));ranks=np.empty(n);ranks[order]=(np.arange(n)+.5)/n
        result[(slice(None),)+index]=ranks
    return result

@lru_cache(maxsize=1)
def artifact():return joblib.load(ARTIFACT)

def _rain_blocks(bank,height):
    saved=artifact();key=(bank.metadata['correction'],bool(bank.metadata.get('observation_assist')),int(height))
    amount=saved['rain_blocks'][key];contexts=saved['contexts'][key]
    group=bank.metadata.get('group')
    if not group:return amount
    match=re.fullmatch(r'wind(\d+)/wet(\d+)/visibility(\d+)',group)
    if not match:raise ValueError('降水情景分组与联合天气库不匹配')
    w,r,v=map(int,match.groups());level=bank.metadata['fallback_level']
    masks=[(contexts[:,0]==w)&(contexts[:,1]==r)&(contexts[:,2]==v),
           (contexts[:,0]==w)&(contexts[:,1]==r),contexts[:,0]==w,np.ones(len(contexts),dtype=bool)]
    selected=amount[masks[level]]
    if len(selected)!=len(bank.blocks):raise ValueError('降水片段与联合情景数量不一致')
    return selected

def precipitation_interval(seconds):
    # Value labelled H is the sum over (H-1,H]. Flight starts at H0 and
    # therefore uses the forecast labelled H0+1 for its first hour.
    return max(1,int(np.ceil(max(0.,seconds-1e-8)/3600)))

class PrecipitationScenarios:
    interval_constant=True
    def __init__(self,engine,bank,height,seed=42,calibrated=True):
        self.engine=engine;self.model=artifact()['model'];self.cache={};self.calibrated=calibrated
        self.point_cache={}
        self.error_quantiles=np.sort(self.model.positive_log_errors)
        self.error_positions=np.linspace(0,1,len(self.error_quantiles))
        self.model_time=pd.Timestamp(engine.initial.valid_time)
        if pd.Timestamp(self.model.metadata['calibration_end'])>=self.model_time:raise ValueError('降水模型校准晚于决策时间')
        uniforms=copula_uniforms(_rain_blocks(bank,height))
        indices=np.random.default_rng(seed).integers(len(uniforms),size=engine.options.samples)
        self.uniforms=uniforms[indices]
        self.metadata=dict(version='precipitation_hurdle_v3',event='precipitation > 0',threshold_changed=False,
            temporal_support='preceding-hour accumulation; first flight hour uses next labelled hour',
            dependence='empirical space-time rank copula; occurrence sampled before intensity',
            calibration='Platt on early validation' if calibrated else 'uncalibrated classifier')

    def field(self,interval):
        if interval in self.cache:return self.cache[interval]
        g=self.engine.frame(interval);previous=self.engine.frame(interval-1)
        try:older=self.engine.frame(interval-2) if interval>=2 else self.engine.provider(-1)
        except (ValueError,IndexError,KeyError):older=previous
        x=features(g.fields,g.valid_time,previous.fields['rain'],older.fields['rain'])
        probability,amount=self.model.predict(x)
        if not self.calibrated:probability=self.model.occurrence.predict_proba(x)[:,1]
        self.cache[interval]=(g,probability.reshape(g.shape),amount.reshape(g.shape))
        return self.cache[interval]

    def point(self,node,seconds):
        interval=precipitation_interval(seconds if self.engine.options.time_aware else 0)
        key=(interval,tuple(node))
        if key in self.point_cache:return self.point_cache[key]
        g,pfield,amountfield=self.field(interval)
        p=float(np.clip(g.sample(pfield,node),0,1));amount=float(g.sample(amountfield,node))
        r=int(np.floor(node[0]/max(g.shape[0]-1,1)*2+.5));c=int(np.floor(node[1]/max(g.shape[1]-1,1)*2+.5))
        latent=self.uniforms[:,min(interval,self.uniforms.shape[1]-1),np.clip(r,0,2),np.clip(c,0,2)]
        wet=latent>1-p
        quantile=np.clip((latent-(1-p))/max(p,1e-12),0,1)
        errors=np.interp(quantile,self.error_positions,self.error_quantiles)
        sampled=np.where(wet,np.maximum(amount*np.exp(errors),np.finfo(float).tiny),0.)
        result=(float(g.sample(g.fields['rain'],node)),sampled,p)
        self.point_cache[key]=result
        return result

def attach_precipitation(engine,bank,height,calibrated=True):
    engine.precipitation=PrecipitationScenarios(engine,bank,height,calibrated=calibrated)
    engine.edges.clear()
    return engine
