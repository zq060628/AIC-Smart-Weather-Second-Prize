"""Validation-only conditional joint residual scenarios, stratified by height and weather."""
from functools import lru_cache
from pathlib import Path
import joblib
import numpy as np

from src.models.uncertainty import ResidualDistribution

ROOT=Path(__file__).resolve().parents[2]
ARTIFACT=ROOT/'outputs/budget/models/conditional_scenarios.joblib'


def regime(wind,rain):
    return (0 if wind<4 else 1 if wind<8 else 2,int(rain>=.2))


def fit_banks(frame,correction,min_rows=256):
    if not frame['split'].eq('validation').all():raise ValueError('情景校准只允许使用 validation 分区')
    banks={}
    for height,part in frame.groupby('height_m'):
        banks[(int(height),None,None)]=ResidualDistribution.fit(part,source='conditional_validation_v1',correction=correction)
        wind=np.select([part.wind_speed<4,part.wind_speed<8],[0,1],default=2)
        wet=(part.rain>=.2).astype(int)
        for (band,rainy),subset in part.assign(_wind=wind,_wet=wet).groupby(['_wind','_wet']):
            if len(subset)>=min_rows:
                banks[(int(height),int(band),int(rainy))]=ResidualDistribution.fit(subset,source='conditional_validation_v1',correction=correction)
    return banks


@lru_cache(maxsize=1)
def artifact():
    return joblib.load(ARTIFACT)


def select_bank(grid,height,decision_time):
    saved=artifact();kind=grid.residual_model.metadata.get('correction','raw')
    banks=saved['banks'].get(kind)
    if banks is None:return grid.residual_model,dict(group='height_only',reason='correction_not_in_conditional_artifact')
    context=getattr(grid,'scenario_context',None) or dict(wind=float(grid.fields['wind_speed'].mean()),rain=float(grid.fields['rain'].mean()))
    band,wet=regime(context['wind'],context['rain']);key=(int(height),band,wet)
    used=key if key in banks else (int(height),None,None);bank=banks[used]
    bank.assert_available(decision_time,kind)
    return bank,dict(version=saved['version'],group=f'{height}m/wind{used[1]}/wet{used[2]}',
                     calibration_rows=len(bank.residuals),fit_partition='validation',fallback=used!=key)
