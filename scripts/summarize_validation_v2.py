"""Generate quantitative summaries and figures from the frozen experiment."""
from pathlib import Path
import sys,json
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scripts.evaluate_external_v2 import Period,OUT

def run():
    plt.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'figure.dpi':160})
    summary=json.loads((OUT/'external_summary.json').read_text());table=pd.DataFrame(summary['summary'])
    frame=pd.read_csv(OUT/'external_cases.csv');metrics=[];all_days=[]
    rng=np.random.default_rng(2026)
    for name,month in [('winter','2026-01'),('summer','2026-07')]:
        p=Period(name);raw=p.raw[p.raw.time.dt.strftime('%Y-%m').eq(month)]
        m=raw[['time','point_id','height_m','gust','gust_reference']].merge(p.predicted[['time','point_id','height_m','gust']],on=['time','point_id','height_m'],suffixes=('_raw','_ai'))
        m['raw_error']=(m.gust_raw-m.gust_reference).abs();m['ai_error']=(m.gust_ai-m.gust_reference).abs();m['day']=m.time.dt.date
        daily=m.groupby('day')[['raw_error','ai_error']].mean();all_days.append(daily)
        indices=rng.integers(len(daily),size=(2000,len(daily)));values=daily.to_numpy()[indices].mean(axis=1)
        gain=1-values[:,1]/values[:,0]
        metrics.append(dict(period=name,rows=len(m),days=len(daily),raw_gust_mae=float(daily.raw_error.mean()),ai_gust_mae=float(daily.ai_error.mean()),
                            relative_reduction=float(1-daily.ai_error.mean()/daily.raw_error.mean()),day_bootstrap_95=np.quantile(gain,[.025,.975]).tolist()))
    (OUT/'external_model_metrics.json').write_text(json.dumps(metrics,indent=2),encoding='utf-8')
    labels={'raw_hard':'原始预报+硬约束','hybrid_hard':'AI+硬约束','fixed_margin':'固定20%余量','legacy_budget':'共同扰动预算','full':'时空情景+站点辅助'}
    shown=table[table.policy.isin(labels)]
    fig,ax=plt.subplots(figsize=(9.5,4.5));x=np.arange(len(shown))
    ax.bar(x,shown.reference_clear,color='#128b80',label='参考阈值内完成')
    ax.bar(x,shown.reference_exceeded,bottom=shown.reference_clear,color='#cf684c',label='完成但参考超限')
    ax.bar(x,shown.tasks-shown.completed,bottom=shown.completed,color='#d9e1e7',label='未返回方案')
    ax.set_xticks(x,shown.policy.map(labels));ax.set_ylabel('任务数 / 248');ax.legend(loc='upper center',bbox_to_anchor=(.5,1.14),ncol=3,frameon=False)
    ax.spines[['top','right']].set_visible(False);fig.tight_layout();fig.savefig(OUT/'method_comparison.png');plt.close(fig)
    fig,ax=plt.subplots(figsize=(8.5,3.5));x=np.arange(2)
    ax.bar(x-.18,[m['raw_gust_mae'] for m in metrics],.36,label='原始预报',color='#7e91a5')
    ax.bar(x+.18,[m['ai_gust_mae'] for m in metrics],.36,label='变量级AI',color='#128b80')
    ax.set_xticks(x,['2026年1月','2026年7月']);ax.set_ylabel('阵风MAE / m/s');ax.legend(frameon=False);ax.spines[['top','right']].set_visible(False)
    fig.tight_layout();fig.savefig(OUT/'external_gust_mae.png');plt.close(fig)
    daily=frame.assign(exceeded=frame.feasible & frame.reference_exceeded.eq(True)).groupby(['day','policy']).exceeded.mean().unstack()
    delta=(daily['full']-daily['legacy_budget']).to_numpy();boot=rng.choice(delta,size=(2000,len(delta))).mean(axis=1)
    observed=dict(reference_exceedance_per_task_delta=float(delta.mean()),day_bootstrap_95=np.quantile(boot,[.025,.975]).tolist(),
        full_accepted_exceedance=4/151,legacy_accepted_exceedance=14/176,
        utility_break_even='25 additional rejected tasks / 10 fewer reference exceedances = 2.5',
        interpretation='full policy preferable under cost = rejected + penalty*reference_exceeded when penalty > 2.5')
    (OUT/'decision_effects.json').write_text(json.dumps(observed,indent=2),encoding='utf-8')
    print(json.dumps(metrics),flush=True)
if __name__=='__main__':run()
