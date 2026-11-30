"""Joint space-time weather-error blocks calibrated on validation data only."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import joblib
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
ARTIFACT=ROOT/'outputs/validation/models/trajectory_scenarios.joblib'
VARIABLES=['wind_speed','gust','rain','visibility','wind_direction']

def prior_visibility(observations,decision_time,max_age_minutes=90,latency_minutes=10):
    """A publication-latency assumption is applied before any observation lookup."""
    decision=pd.Timestamp(decision_time)
    available=observations[(observations.time<=decision-pd.Timedelta(minutes=latency_minutes)) &
                           (observations.time>=decision-pd.Timedelta(minutes=max_age_minutes))]
    available=available.dropna(subset=['visibility']).sort_values('time')
    if available.empty:return None
    row=available.iloc[-1]
    return dict(value=float(row.visibility),observed_at=str(row.time),age_minutes=(decision-row.time).total_seconds()/60,
                station='ZSHC',latency_minutes=latency_minutes,source='IEM METAR',scope='regional station visibility persistence')

@lru_cache(maxsize=1)
def historical_observations():
    frame=pd.read_parquet(ROOT/'data/processed/paired/real_weather_pairs.parquet',columns=['time','visibility_reference'])
    frame=frame.rename(columns={'visibility_reference':'visibility'}).drop_duplicates('time')
    frame.time=pd.to_datetime(frame.time,utc=True)
    return frame.sort_values('time')

@dataclass
class TrajectoryBank:
    columns:list
    blocks:np.ndarray  # calibration start, hour offset, sample row, sample col, variable
    contexts:np.ndarray  # forecast wind regime, precipitation regime, prior visibility regime
    metadata:dict

    def sample(self,count=256,seed=42):
        return self.blocks[np.random.default_rng(seed).integers(len(self.blocks),size=count),0,1,1,:]

    def select(self,wind,rain,visibility=None,min_blocks=24):
        from src.models.scenario_calibration import regime
        w,r=regime(wind,rain);v=0 if visibility is not None and visibility<3000 else 1 if visibility is not None and visibility<8000 else 2
        # Fall back in a fixed order; never choose grouping from external outcomes.
        masks=[(self.contexts[:,0]==w)&(self.contexts[:,1]==r)&(self.contexts[:,2]==v),
               (self.contexts[:,0]==w)&(self.contexts[:,1]==r),self.contexts[:,0]==w,np.ones(len(self.blocks),dtype=bool)]
        for level,mask in enumerate(masks):
            if mask.sum()>=min_blocks or level==3:break
        return TrajectoryBank(self.columns,self.blocks[mask],self.contexts[mask],
                              {**self.metadata,'group':f'wind{w}/wet{r}/visibility{v}','fallback_level':level,'blocks':int(mask.sum())})

    def draw_trajectories(self,count=256,seed=42):
        return self.blocks[np.random.default_rng(seed).integers(len(self.blocks),size=count)]

    def assert_available(self,decision_time,correction=None):
        if pd.Timestamp(self.metadata['calibration_end'])>=pd.Timestamp(decision_time):raise ValueError('情景校准须早于任务决策时间')
        if correction and correction!=self.metadata['correction']:raise ValueError('校正模型与时空情景不匹配')

def sample_draws(draws,node,seconds,shape):
    """Bilinear space and linear time interpolation, preserving scenario identity."""
    hour=np.clip(seconds/3600,0,draws.shape[1]-1)
    t=int(hour);u=min(t+1,draws.shape[1]-1);ft=hour-t
    r=np.clip(node[0]/max(shape[0]-1,1)*(draws.shape[2]-1),0,draws.shape[2]-1)
    c=np.clip(node[1]/max(shape[1]-1,1)*(draws.shape[3]-1),0,draws.shape[3]-1)
    r0,c0=int(r),int(c);r1=min(r0+1,draws.shape[2]-1);c1=min(c0+1,draws.shape[3]-1);fr,fc=r-r0,c-c0
    def space(i):
        return (1-fr)*((1-fc)*draws[:,i,r0,c0]+fc*draws[:,i,r0,c1])+fr*((1-fc)*draws[:,i,r1,c0]+fc*draws[:,i,r1,c1])
    return (1-ft)*space(t)+ft*space(u)

def fit_trajectory_banks(frame,correction,observation_assist=False,horizon=2):
    if not frame.split.eq('validation').all():raise ValueError('只能用 validation 校准时空情景')
    frame=frame.copy();frame.time=pd.to_datetime(frame.time,utc=True)
    observations=frame[['time','visibility_reference']].drop_duplicates('time').rename(columns={'visibility_reference':'visibility'})
    banks={}
    for height,part in frame.groupby('height_m'):
        times=pd.DatetimeIndex(sorted(part.time.unique()));points=sorted(part.point_id.unique())
        if len(points)!=9:raise ValueError('时空校准需要完整 3×3 采样点')
        full=part.set_index(['time','point_id']).reindex(pd.MultiIndex.from_product([times,points],names=['time','point_id']))
        forecast=full[VARIABLES].to_numpy(float).reshape(len(times),3,3,5)
        reference=full[[c+'_reference' for c in VARIABLES]].to_numpy(float).reshape(len(times),3,3,5)
        blocks=[];contexts=[]
        for i in range(len(times)-horizon):
            if times[i+horizon]-times[i]!=pd.Timedelta(hours=horizon):continue
            predicted=forecast[i:i+horizon+1].copy();actual=reference[i:i+horizon+1]
            obs=prior_visibility(observations,times[i]) if observation_assist else None
            if observation_assist and obs is None:continue
            if obs:predicted[:,:,:,3]=obs['value']
            residual=actual-predicted;residual[:,:,:,4]=(residual[:,:,:,4]+180)%360-180
            if not np.isfinite(residual).all():continue
            wind=float(forecast[i,:,:,0].mean());rain=float(forecast[i,:,:,2].mean())
            from src.models.scenario_calibration import regime
            w,r=regime(wind,rain);vis=obs['value'] if obs else 10000.
            contexts.append([w,r,0 if vis<3000 else 1 if vis<8000 else 2]);blocks.append(residual)
        if len(blocks)<24:raise ValueError('连续完整校准片段不足')
        banks[int(height)]=TrajectoryBank(VARIABLES,np.asarray(blocks,dtype=np.float32),np.asarray(contexts),
            dict(version='joint_space_time_blocks_v2',fit_partition='validation',correction=correction,
                 observation_assist=observation_assist,horizon_hours=horizon,calibration_start=str(times.min()),calibration_end=str(times.max()),
                 sample_grid=[3,3],scenario_dependence='joint consecutive 3-hour, 9-point residual blocks'))
    return banks

@lru_cache(maxsize=1)
def trajectory_artifact():return joblib.load(ARTIFACT)

def select_trajectory_bank(grid,height,decision_time,observation=None):
    kind=grid.residual_model.metadata.get('correction','raw')
    base=trajectory_artifact()['banks'][(kind,bool(observation))][height]
    context=getattr(grid,'scenario_context',None) or dict(wind=float(grid.fields['wind_speed'].mean()),rain=float(grid.fields['rain'].mean()))
    bank=base.select(context['wind'],context['rain'],observation['value'] if observation else None)
    bank.assert_available(decision_time,kind)
    return bank
