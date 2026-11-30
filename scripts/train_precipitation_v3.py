from pathlib import Path
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
import joblib
from lightgbm import LGBMClassifier,LGBMRegressor
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss,log_loss
from src.models.precipitation import RainHurdle,frame_features,ARTIFACT
from src.models.trajectory_scenarios import trajectory_artifact,prior_visibility,VARIABLES
from src.models.replay_service import hybrid_replay_artifacts

def run():
    source=ROOT/'data/processed/paired/real_weather_pairs.parquet'
    data=pd.read_parquet(source);data.time=pd.to_datetime(data.time,utc=True)
    data=data[data.height_m.eq(80)&data.split.isin(['train','validation'])]
    ordered,x=frame_features(data);y=ordered.rain_reference.gt(0).to_numpy(int)
    train=ordered.split.eq('train').to_numpy();validation=ordered.split.eq('validation').to_numpy()
    # Chronological internal calibration/assessment, with a one-day gap.
    cutoff=pd.Timestamp('2025-10-10',tz='UTC')
    calibrate=validation&(ordered.time<cutoff).to_numpy();assess=validation&(ordered.time>=cutoff+pd.Timedelta(days=1)).to_numpy()
    occurrence=LGBMClassifier(n_estimators=150,num_leaves=15,max_depth=5,min_child_samples=100,reg_lambda=10,
        learning_rate=.05,random_state=42,n_jobs=2,verbosity=-1)
    occurrence.fit(x[train],y[train])
    raw=np.clip(occurrence.predict_proba(x)[:,1],1e-6,1-1e-6)
    calibration=LogisticRegression(C=1.,random_state=42).fit(np.log(raw[calibrate]/(1-raw[calibrate])).reshape(-1,1),y[calibrate])
    intensity=LGBMRegressor(n_estimators=150,num_leaves=15,max_depth=5,min_child_samples=100,reg_lambda=10,
        learning_rate=.05,random_state=42,n_jobs=2,verbosity=-1)
    wet=train&y.astype(bool);intensity.fit(x[wet],np.log(ordered.rain_reference.to_numpy()[wet]))
    errors=np.log(ordered.rain_reference.to_numpy()[calibrate&y.astype(bool)])-intensity.predict(x[calibrate&y.astype(bool)])
    model=RainHurdle(occurrence,calibration,intensity,errors,dict(version='hurdle_v3',fit_partition='train',
        train_end=str(ordered[ordered.split.eq('train')].time.max()),calibration_end=str(ordered.loc[calibrate,'time'].max()),
        calibration_partition='early_validation',assessment_start=str(ordered.loc[assess,'time'].min()),event='reference rain > 0',threshold=0.))
    probs,_=model.predict(x[assess]);manifest=dict(model=model.metadata,train_rows=int(train.sum()),calibration_rows=int(calibrate.sum()),
        internal_assessment_rows=int(assess.sum()),internal_brier_raw=float(brier_score_loss(y[assess],ordered.rain.to_numpy()[assess]>0)),
        internal_brier_classifier=float(brier_score_loss(y[assess],raw[assess])),internal_brier_calibrated=float(brier_score_loss(y[assess],probs)),
        external_rows_used=0,data_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
    # Align observed rain blocks with the existing jointly sampled weather blocks.
    allval=pd.read_parquet(source,filters=[('split','=','validation')]);allval.time=pd.to_datetime(allval.time,utc=True)
    hybrid=hybrid_replay_artifacts()[0].predict(allval[[c for c in allval if not c.endswith('_reference')]])
    keys=['time','point_id','height_m'];hybrid=hybrid.merge(allval[keys+[c for c in allval if c.endswith('_reference')]],on=keys,validate='one_to_one')
    banks=trajectory_artifact()['banks'];blocks={};contexts={}
    for (kind,assist),heights in banks.items():
        frame=allval if kind=='raw' else hybrid
        obs=frame[['time','visibility_reference']].drop_duplicates('time').rename(columns={'visibility_reference':'visibility'})
        for height,bank in heights.items():
            part=frame[frame.height_m.eq(height)];times=pd.DatetimeIndex(sorted(part.time.unique()));points=sorted(part.point_id.unique())
            full=part.set_index(['time','point_id']).reindex(pd.MultiIndex.from_product([times,points],names=['time','point_id']))
            ref=full[[c+'_reference' for c in VARIABLES]].to_numpy(float).reshape(len(times),3,3,5)
            pred=full[VARIABLES].to_numpy(float).reshape(len(times),3,3,5);amount=[]
            for i in range(len(times)-2):
                if times[i+2]-times[i]!=pd.Timedelta(hours=2):continue
                if assist and prior_visibility(obs,times[i]) is None:continue
                if not np.isfinite(ref[i:i+3]-pred[i:i+3]).all():continue
                amount.append(ref[i:i+3,:,:,VARIABLES.index('rain')])
            assert len(amount)==len(bank.blocks)
            key=(kind,assist,height);blocks[key]=np.array(amount);contexts[key]=bank.contexts
    ARTIFACT.parent.mkdir(parents=True,exist_ok=True);joblib.dump(dict(model=model,rain_blocks=blocks,contexts=contexts),ARTIFACT,compress=3)
    manifest['artifact_sha256']=hashlib.sha256(ARTIFACT.read_bytes()).hexdigest()
    ARTIFACT.with_suffix('.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(manifest),flush=True)
if __name__=='__main__':run()
