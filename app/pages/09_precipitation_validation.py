from pathlib import Path
import json
import ast
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from app.ui.theme import plotly_layout

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'outputs/rain'
LABELS={'additive_v2':'连续降水残差','interval_only':'残差模型＋小时累计量',
        'hard_only':'预报雨量直接判定','hurdle_uncalibrated':'降水发生与雨量（原始概率）',
        'hurdle_calibrated':'降水发生与雨量（校准概率）'}
st.title('零降水任务：模型对照')
st.caption('DJI Mavic 3E · 要求飞行期间无降水 · 降水阈值 0 mm/h · 整程超限情景预算 10%')
if not (OUT/'summary.json').exists():st.info('尚未载入降水模型对照结果。');st.stop()
root=json.loads((OUT/'root_cause_summary.json').read_text())
report=json.loads((OUT/'summary.json').read_text());data=pd.DataFrame(report['summary']);cases=pd.read_csv(OUT/'cases.csv')
restored=data[data.policy.eq('hurdle_calibrated')].set_index('partition')
a,b,c=st.columns(3)
a.metric('1月、7月可行航线',f"{int(restored.loc['development','completed'])} / {int(restored.loc['development','tasks'])}")
b.metric('4月可行航线',f"{int(restored.loc['holdout','completed'])} / {int(restored.loc['holdout','tasks'])}")
c.metric('整程超限情景预算','10%')
st.caption('上方数量为概率校准模型的规划结果；分母为任务总数。参考天气由 ERA5 风雨资料与 ZSHC 站点能见度组成，用于检查生成航线的气象条件。')
part=st.radio('评估资料',['holdout','development'],format_func=lambda x:'2026年4月 · 60个任务' if x=='holdout' else '2026年1月、7月 · 124个任务',horizontal=True)
selected=data[data.partition.eq(part)]
fig=go.Figure()
fig.add_bar(x=selected.policy.map(LABELS),y=selected.reference_clear,name='有航线 · 参考天气未超限',marker_color='#54d2b2')
fig.add_bar(x=selected.policy.map(LABELS),y=selected.reference_exceeded,name='有航线 · 参考天气超限',marker_color='#df6957')
fig.add_bar(x=selected.policy.map(LABELS),y=selected.tasks-selected.completed,name='无可行航线',marker_color='#546774')
fig.update_layout(**plotly_layout(None,380,barmode='stack',yaxis_title='任务数',legend=dict(orientation='h',y=1.12)))
st.plotly_chart(fig,width='stretch')
shown=selected.assign(方法=selected.policy.map(LABELS)).rename(columns={'tasks':'任务数','completed':'生成可行航线数','reference_exceeded':'参考超限数（小时累计量）','legacy_reference_exceeded':'参考超限数（小时插值）','reference_clear':'参考天气未超限航线数','p95_seconds':'计算耗时95分位（秒）'})
st.dataframe(shown[['方法','任务数','生成可行航线数','参考超限数（小时累计量）','参考超限数（小时插值）','参考天气未超限航线数','计算耗时95分位（秒）']].round(2),hide_index=True,width='stretch')
st.caption('计算耗时95分位：95%的任务计算在该时间内完成。参考超限数统计已生成的航线中，风速、侧风、阵风、降水或能见度至少一项超出机型阈值的数量。')
st.caption('“小时累计量”按任务覆盖的降水累计时段评价；“小时插值”按相邻小时的线性插值评价。')
with st.expander('五种方法的区别'):
    st.write('连续降水残差：在预报雨量上叠加历史误差。残差模型＋小时累计量：按航程覆盖的小时读取降水。预报雨量直接判定：直接将预报雨量与机型阈值比较。')
    st.write('降水发生与雨量：先预测是否降水，再计算有雨情景的雨量。原始概率使用分类模型输出；校准概率按验证集中的降水频率调整输出。')
st.markdown('**降水计算方法**')
st.caption(f"1月、7月的124个任务中，{root['nominal_dry_but_scenario_rain_over_budget']} 个起点的预报降水量为零，连续残差模型采样后的降水情景占比超过预算。")
st.write('模型先预测降水发生概率，再生成有雨情景的雨量；无雨情景取零。降水量按航程覆盖的小时累计时段读取。各组使用相同气象阈值、情景预算、航时与电量上限。')
with st.expander('逐任务复核',expanded=True):
    subset=cases[cases.partition.eq(part)];stamp=st.selectbox('起飞时间（北京时间）',sorted(subset.time.unique()),format_func=lambda t:pd.Timestamp(t).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M'))
    one=subset[subset.time.eq(stamp)].copy();one['方法']=one.policy.map(LABELS)
    one['起点降水情景占比（%）']=one.start_rain_probability*100;one['整程超限情景占比（%）']=one.scenario_exceedance*100
    one['航时 min']=one.duration_s/60
    factors={'rain':'降水','wind':'风速','crosswind':'侧风','gust':'阵风','visibility':'能见度'}
    one['参考超限因素']=one.reference_factors.fillna('[]').map(lambda v:'、'.join(factors.get(x,x) for x in ast.literal_eval(v)))
    one['参考超限因素']=one['参考超限因素'].where(one.feasible,'未评价').replace('','无')
    one['是否生成航线']=one.feasible.map({True:'是',False:'否'})
    one['参考天气超限']=one.reference_exceeded.map({True:'是',False:'否'}).fillna('未评价')
    one=one.rename(columns={'energy_wh':'能耗（Wh）','航时 min':'航时（分钟）'})
    st.dataframe(one[['方法','是否生成航线','起点降水情景占比（%）','整程超限情景占比（%）','参考天气超限','参考超限因素','航时（分钟）','能耗（Wh）']].round(2),hide_index=True,width='stretch')
    st.caption('起点占比统计起点出现降水的情景；整程占比统计沿途任一气象因素超限的情景，同一情景多处超限只计一次。10%预算约束整程占比。未生成航线的任务不计算整程指标，参考天气栏显示“未评价”。')
    from api.adapters.core_adapter import real_test_data
    from urllib.parse import urlencode
    hour=int((pd.Timestamp(stamp)-real_test_data().time.min()).total_seconds()/3600)
    st.link_button('在三维中打开所选时刻的校准模型任务','http://127.0.0.1:5174/?'+urlencode(dict(mode='REAL_HISTORICAL',hour=hour,altitude=80,spatial='local',policy='budget',timed='1',turn=90,observations='1',profile='mavic3e_inspection',budget=.1,duration=31.5,energy=53.9,start_r=6,start_c=6,goal_r=14,goal_c=14,scenarios='trajectory',rain_model='hurdle')))
st.download_button('下载完整对照结果',(OUT/'cases.csv').read_bytes(),'mavic3e-rain-comparison.csv','text/csv')
with st.expander('模型参数与数据分区'):
    st.download_button('下载降水模型参数',(OUT/'models/precipitation_hurdle.json').read_bytes(),'precipitation-model.json','application/json')
    st.download_button('下载降水实验配置',json.dumps(report['protocol'],ensure_ascii=False,indent=2),'precipitation-protocol.json','application/json')
