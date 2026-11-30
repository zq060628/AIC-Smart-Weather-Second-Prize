from pathlib import Path
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
import joblib
from src.models.trajectory_scenarios import fit_trajectory_banks,ARTIFACT
from src.models.replay_service import hybrid_replay_artifacts

def run():
    path=ROOT/'data/processed/paired/real_weather_pairs.parquet'
    data=pd.read_parquet(path,filters=[('split','=','validation')]);data.time=pd.to_datetime(data.time,utc=True)
    model=hybrid_replay_artifacts()[0]
    safe=[c for c in data if not c.endswith('_reference') and not c.startswith('pair_usable')]
    forecast=model.predict(data[safe]);keys=['time','point_id','height_m']
    hybrid=forecast.merge(data[keys+[c for c in data if c.endswith('_reference')]],on=keys,validate='one_to_one')
    banks={(kind,assist):fit_trajectory_banks(frame,kind,assist) for kind,frame in [('raw',data),(model.kind,hybrid)] for assist in [False,True]}
    ARTIFACT.parent.mkdir(parents=True,exist_ok=True);joblib.dump({'version':'trajectory_v2','banks':banks},ARTIFACT,compress=3)
    manifest=dict(version='trajectory_v2',test_rows_used=0,source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        artifact_sha256=hashlib.sha256(ARTIFACT.read_bytes()).hexdigest(),groups={str(k):{h:{**b.metadata,'blocks':len(b.blocks)} for h,b in v.items()} for k,v in banks.items()})
    ARTIFACT.with_suffix('.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Calibrated',len(banks),'variants from validation only',flush=True)
if __name__=='__main__':run()
