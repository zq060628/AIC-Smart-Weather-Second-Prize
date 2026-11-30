from pathlib import Path
import sys,json,ast
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from sklearn.metrics import brier_score_loss
from src.models.precipitation import artifact,frame_features

OUT=ROOT/'outputs/rain'
def run():
    cases=pd.read_csv(OUT/'cases.csv');summary=json.loads((OUT/'summary.json').read_text())
    selected=cases[cases.policy.eq('hurdle_calibrated')];metrics={};rng=np.random.default_rng(2026)
    for part,group in selected.groupby('partition'):
        completed=group[group.feasible];failures=completed[completed.reference_exceeded.eq(True)]
        daily=group.assign(clear=group.feasible&group.reference_exceeded.eq(False)).groupby('day')[['feasible','clear']].mean()
        boots=daily.to_numpy()[rng.integers(len(daily),size=(2000,len(daily)))].mean(axis=1)
        metrics[part]=dict(tasks=len(group),completed=len(completed),reference_exceeded=len(failures),
            reference_rain_exceeded=sum('rain' in ast.literal_eval(v) for v in completed.reference_factors),
            completion_day_bootstrap_95=np.quantile(boots[:,0],[.025,.975]).tolist(),
            clear_completion_day_bootstrap_95=np.quantile(boots[:,1],[.025,.975]).tolist(),
            failure_cases=failures[['time','reference_factors','scenario_exceedance']].to_dict('records'))
    spring=pd.read_parquet(OUT/'spring_pairs.parquet',filters=[('height_m','=',80)]);spring.time=pd.to_datetime(spring.time,utc=True)
    data,x=frame_features(spring);take=data.time.dt.month.eq(4).to_numpy();y=data.rain_reference.gt(0).to_numpy()[take]
    model=artifact()['model'];prob,_=model.predict(x[take]);raw=model.occurrence.predict_proba(x[take])[:,1]
    metrics['holdout_probability']=dict(rows=len(y),raw_binary_brier=float(brier_score_loss(y,data.rain.gt(0).to_numpy()[take])),
        uncalibrated_brier=float(brier_score_loss(y,raw)),calibrated_brier=float(brier_score_loss(y,prob)))
    reliability=pd.DataFrame(dict(probability=prob,event=y));reliability['bin']=pd.cut(prob,[0,.02,.05,.1,.2,.4,.6,.8,1],include_lowest=True)
    reliability.groupby('bin',observed=True).agg(count=('event','size'),predicted=('probability','mean'),observed=('event','mean')).to_csv(OUT/'holdout_reliability.csv')
    (OUT/'analysis.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2),encoding='utf-8')
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'figure.dpi':160})
    labels={'additive_v2':'原连续残差','interval_only':'仅时段修正','hard_only':'名义降水约束','hurdle_uncalibrated':'两部分/未校准','hurdle_calibrated':'两部分/校准'}
    fig,axes=plt.subplots(1,2,figsize=(11,4.2))
    for ax,part,title in zip(axes,['development','holdout'],['原124任务复核','4月60任务新时段']):
        rows=[r for r in summary['summary'] if r['partition']==part];x=np.arange(len(rows))
        clear=np.array([r['reference_clear'] for r in rows]);bad=np.array([r['reference_exceeded'] for r in rows])
        ax.bar(x,clear,color='#148d83',label='参考阈值内完成');ax.bar(x,bad,bottom=clear,color='#d76c50',label='参考超限')
        ax.set_xticks(x,[labels[r['policy']] for r in rows],rotation=20,ha='right');ax.set_title(title);ax.set_ylabel('完成任务数');ax.spines[['top','right']].set_visible(False)
        for index,row in enumerate(rows):ax.text(index,row['completed']+.5,str(row['completed']),ha='center')
    axes[0].legend(frameon=False);fig.tight_layout();fig.savefig(OUT/'mavic_comparison.png');plt.close(fig)
    print(json.dumps(metrics,ensure_ascii=False),flush=True)
if __name__=='__main__':run()
