"""Read-only analysis of frozen external-period experiment artifacts."""
from pathlib import Path
import json
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from app.ui.theme import plotly_layout

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'outputs/validation'
LABELS={'raw_hard':'原始预报 + 硬约束','hybrid_hard':'校正预报 + 机型约束','fixed_margin':'固定20%余量',
    'legacy_budget':'共同扰动预算','trajectory_no_observation':'时空情景 / 无站点辅助','full':'完整方案',
    'full_no_ai':'关闭气象校正','full_static':'去除到达时间','full_unconditional':'去除条件分组'}
st.title('独立时段验证')
st.caption('2026年冬、夏两季 · 冻结模型 · 按天气日配对统计')
path=OUT/'external_summary.json'
if not path.exists():
    st.info('尚未载入独立时段实验结果。');st.stop()
report=json.loads(path.read_text(encoding='utf-8'));table=pd.DataFrame(report['summary'])
frame=pd.read_csv(OUT/'external_cases.csv');full=table[table.policy.eq('full')].iloc[0]
a,b,c,d=st.columns(4)
a.metric('独立天气日',frame.day.nunique());b.metric('任务条件',int(full.tasks));c.metric('完整方案完成量',int(full.completed));d.metric('参考阈值内完成',int(full.reference_clear))
tab1,tab2,tab3,tab4=st.tabs(['方法对比','消融与逐日表现','案例复核','预算与任务可用性'])
with tab1:
    selected=table[table.policy.isin(['raw_hard','hybrid_hard','fixed_margin','legacy_budget','full'])]
    fig=go.Figure()
    fig.add_bar(name='参考阈值内完成',x=selected.policy.map(LABELS),y=selected.reference_clear,marker_color='#54d2b2')
    fig.add_bar(name='完成但参考天气超限',x=selected.policy.map(LABELS),y=selected.reference_exceeded,marker_color='#df6957')
    fig.add_bar(name='未返回方案',x=selected.policy.map(LABELS),y=selected.tasks-selected.completed,marker_color='#546774')
    fig.update_layout(**plotly_layout(None,390,barmode='stack',yaxis_title='任务数量',legend=dict(orientation='h',y=1.12)))
    st.plotly_chart(fig,width='stretch')
    display=table.assign(方法=table.policy.map(LABELS)).rename(columns={'tasks':'任务数','completed':'完成数','reference_clear':'参考阈值内完成数','reference_exceeded':'参考超限数','p95_seconds':'P95计算秒','mean_duration_s':'平均航时秒','mean_energy_wh':'平均能耗Wh'})
    st.dataframe(display[['方法','任务数','完成数','参考阈值内完成数','参考超限数','平均航时秒','平均能耗Wh','P95计算秒']].round(2),hide_index=True,width='stretch')
    st.caption('参考：ERA5区域风雨与ZSHC站点能见度；任务条件为预设端点与演示四旋翼。各策略采用相同天气输入、端点、物理阈值和资源上限。')
with tab2:
    rows=[{'对照':LABELS[p],'完整方案增量 / 百分点':100*v['clear_completion_delta'],'95%下限':100*v['day_bootstrap_95'][0],'95%上限':100*v['day_bootstrap_95'][1]} for p,v in report['paired_clear_completion'].items() if p!='full']
    st.dataframe(pd.DataFrame(rows).round(2),hide_index=True,width='stretch')
    st.caption('指标为每个任务条件中参考阈值内完成的比例；62个UTC天气日为重采样单位，2000次配对Bootstrap。')
    daily=frame.assign(clear=frame.feasible & frame.reference_exceeded.eq(False)).groupby(['day','policy']).clear.mean().reset_index()
    fig=go.Figure()
    for policy in ['hybrid_hard','legacy_budget','full']:
        part=daily[daily.policy.eq(policy)];fig.add_scatter(x=part.day,y=part.clear,mode='lines+markers',name=LABELS[policy])
    fig.update_layout(**plotly_layout(None,350,yaxis_title='当日参考阈值内完成比例'))
    st.plotly_chart(fig,width='stretch')
with tab3:
    a,b,c=st.columns(3);day=a.selectbox('天气日',sorted(frame.day.unique()));times=sorted(frame[frame.day.eq(day)].time.unique())
    stamp=b.selectbox('UTC时刻',times);route=c.selectbox('端点组',[0,1],format_func=lambda n:'西南 → 东北' if n==0 else '西北 → 东南')
    selected=frame[frame.time.eq(stamp)&frame.route_id.eq(route)].copy();selected['方法']=selected.policy.map(LABELS)
    selected['整程超限比例（%）']=selected.scenario_exceedance*100
    shown=selected[['方法','feasible','整程超限比例（%）','reference_exceeded','duration_s','energy_wh','reason']].rename(columns={'feasible':'路线可行','reference_exceeded':'参考气象超限','duration_s':'航时（秒）','energy_wh':'能耗（Wh）','reason':'规划结果说明'})
    st.dataframe(shown,hide_index=True,width='stretch')
    from api.adapters.core_adapter import real_test_data
    from urllib.parse import urlencode
    hour=int((pd.Timestamp(stamp)-real_test_data().time.min()).total_seconds()/3600)
    start,goal=([(2,2),(18,18)] if route==0 else [(2,18),(18,2)])
    st.link_button('在三维中打开同条件任务','http://127.0.0.1:5174/?'+urlencode(dict(mode='REAL_HISTORICAL',hour=hour,altitude=80,profile='demo_quad',spatial='local',budget=.1,duration=60,energy=240,scenarios='trajectory',observations=1,start_r=start[0],start_c=start[1],goal_r=goal[0],goal_c=goal[1])))
    st.caption('本页实验采用连续降水残差；三维工作台采用时空相关误差和降水发生与雨量模型。')
with tab4:
    frontier=OUT/'budget_frontier_summary.json'
    if frontier.exists():
        values=json.loads(frontier.read_text())+[dict(budget=.1,tasks=248,completed=int(full.completed),reference_exceeded=int(full.reference_exceeded))]
        data=pd.DataFrame(values).sort_values('budget');data['参考阈值内完成']=data.completed-data.reference_exceeded
        fig=go.Figure()
        fig.add_scatter(x=data.budget*100,y=data.completed,mode='lines+markers',name='完成任务',line=dict(color='#54d2b2'))
        fig.add_scatter(x=data.budget*100,y=data.reference_exceeded,mode='lines+markers',name='参考天气超限',line=dict(color='#df6957'))
        fig.update_layout(**plotly_layout(None,340,xaxis_title='模型情景预算（%）',yaxis_title='任务数 / 248'))
        st.plotly_chart(fig,width='stretch')
        st.dataframe(data.rename(columns={'budget':'情景预算','tasks':'任务数','completed':'完成数','reference_exceeded':'参考超限数'}),hide_index=True,width='stretch')
        st.caption('各组使用相同模型与测试月份；横轴为整程风险预算，纵轴为任务数量。默认预算为 10%。')
    metric_path=OUT/'external_model_metrics.json'
    if metric_path.exists():
        st.markdown('**独立时段阵风校正**')
        st.dataframe(pd.DataFrame([{'时段':'冬季' if m['period']=='winter' else '夏季','原始预报 MAE（m/s）':m['raw_gust_mae'],'校正预报 MAE（m/s）':m['ai_gust_mae'],'下降 %':m['relative_reduction']*100} for m in json.loads(metric_path.read_text())]).round(3),hide_index=True,width='stretch')
st.download_button('下载全部逐任务结果', (OUT/'external_cases.csv').read_bytes(),'aeroweather-external-validation.csv','text/csv')
with st.expander('实验配置与数据版本'):
    st.download_button('下载独立时段实验配置',json.dumps(report['protocol'],ensure_ascii=False,indent=2),'external-protocol.json','application/json')
