from pathlib import Path
import sys,json,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
import joblib
from src.models.scenario_calibration import fit_banks,ARTIFACT
from src.models.replay_service import hybrid_replay_artifacts


def run():
    path=ROOT/'data/processed/paired/real_weather_pairs.parquet'
    frame=pd.read_parquet(path,filters=[('split','=','validation')]);frame.time=pd.to_datetime(frame.time,utc=True)
    model=hybrid_replay_artifacts()[0]
    columns=[c for c in frame if not c.endswith('_reference') and c not in {'pair_usable_full_risk','source_reference'}]
    predicted=model.predict(frame[columns])
    keys=['time','latitude','longitude','height_m']
    reference=frame[keys+[c for c in frame if c.endswith('_reference')]]
    hybrid=predicted.merge(reference,on=keys,validate='one_to_one')
    # Missing reference variables are removed only from calibration, never from planning availability.
    targets=[c for c in reference if c.endswith('_reference') and c!='source_reference']
    raw=frame.dropna(subset=targets);hybrid=hybrid.dropna(subset=targets)
    banks={'raw':fit_banks(raw,'raw'),model.kind:fit_banks(hybrid,model.kind)}
    result=dict(version='conditional_joint_validation_v1',banks=banks)
    ARTIFACT.parent.mkdir(parents=True,exist_ok=True);joblib.dump(result,ARTIFACT)
    manifest=dict(version=result['version'],fit_partition='validation',test_rows_used=0,
                  groups={kind:{str(key):len(bank.residuals) for key,bank in groups.items()} for kind,groups in banks.items()},
                  calibration_start=str(frame.time.min()),calibration_end=str(frame.time.max()),
                  model_sha256=hashlib.sha256(ARTIFACT.read_bytes()).hexdigest(),dataset_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    ARTIFACT.with_suffix('.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(manifest),flush=True)


if __name__=='__main__':run()
