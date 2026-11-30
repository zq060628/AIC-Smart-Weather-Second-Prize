"""Acquire new calendar periods without selecting dates by their outcomes."""
from pathlib import Path
import sys, json, hashlib
from datetime import datetime, timezone
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pandas as pd
from src.data.real_dataset import load_validation_config,sampling_points,align_forecast_reference
from src.data.providers import OpenMeteoPreviousRunsProvider,OpenMeteoERA5Provider,IEMMetarVisibilityProvider,WeatherRequest
from src.data.height_semantics import expand_supported_heights

OUT=ROOT/'outputs/validation'
PERIODS=[('winter','2026-01-01','2026-01-31'),('summer','2026-07-01','2026-07-31')]

def run():
    OUT.mkdir(parents=True,exist_ok=True)
    protocol=dict(created_at=datetime.now(timezone.utc).isoformat(),periods=PERIODS,
        evaluation_hours_utc=[0,6],routes=[[[2,2],[18,18]],[[2,18],[18,2]]],
        heights=[80],calibration='existing 2025 validation partition only',
        statistical_unit='UTC weather day; two departure times and two routes clustered together',
        date_selection='complete predeclared winter and summer months, no event selection from outcomes')
    path=OUT/'acquisition_protocol.json'
    if not path.exists():path.write_text(json.dumps(protocol,indent=2),encoding='utf-8')
    cfg=load_validation_config(ROOT/'config/validation_mvp.yaml');points=sampling_points(cfg)
    for name,start,end in PERIODS:
        output=OUT/f'{name}_pairs.parquet'
        if output.exists():print(name,'cached',flush=True);continue
        # One preceding day supplies causal lag features and station history.
        begin=(pd.Timestamp(start)-pd.Timedelta(days=1)).date().isoformat()
        cache=ROOT/'data/raw/external_v2'/name
        req=WeatherRequest(points,begin,end,cache/'forecast',24)
        f=OpenMeteoPreviousRunsProvider().fetch(req);f['visibility']=10000.;f['visibility_source']='assumed_10000m_provider_unavailable'
        print(name,'forecast acquired',flush=True)
        r=OpenMeteoERA5Provider().fetch(WeatherRequest(points,begin,end,cache/'reference',24))
        m=IEMMetarVisibilityProvider().fetch('ZSHC',begin,(pd.Timestamp(end)+pd.Timedelta(days=1)).date().isoformat(),cache/'reference')
        m.to_parquet(OUT/f'{name}_observations.parquet',index=False)
        pair=align_forecast_reference(expand_supported_heights(f,'forecast'),expand_supported_heights(r,'reference'),m)
        pair['split']='external';pair.to_parquet(output,index=False)
        manifest=dict(period=name,rows=len(pair),start=str(pair.time.min()),end=str(pair.time.max()),
            sha256=hashlib.sha256(output.read_bytes()).hexdigest(),reference='ERA5 regional wind/rain plus ZSHC point-observed visibility',
            raw={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in cache.rglob('*') if p.is_file()})
        (OUT/f'{name}_manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        print(name,'saved',len(pair),flush=True)

if __name__=='__main__':run()
