import {useState} from 'react'
import {ShieldCheck,RefreshCw} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {useAppStore} from '../store'
import {activeRoute} from '../domain/mission'
import {MODEL_NAMES} from '../domain/models'
import type {MissionController} from '../application/missionController'
const actions={keep:'保持原路线',local:'局部调整',global:'重新规划',no_feasible:'需要调整任务'}
export function BudgetPanel({controller}:{controller:MissionController}) {
  const s=useAppStore(useShallow(s=>({config:s.config,mission:s.mission,selected:s.selectedRoute,replanned:s.replanned,
    decision:s.stableDecision,history:s.stableHistory,busy:s.planning||s.replanning||!!s.error})))
  const [switchCost,setSwitchCost]=useState(30)
  if(!s.config.budget_enabled)return null
  const route=activeRoute(s.mission,s.replanned,s.selected),report=route?.budget_report
  const percent=report?.scenario_exceedance
  const canUpdate=!!s.mission?.routes.budget&&(s.selected==='replanned'||(s.selected==='budget'&&!s.history.length))
  return <section className="budget-card" aria-label="整程风险预算">
    <div className="section-title"><span><ShieldCheck size={17}/> 整程风险预算</span><b>{(s.config.risk_budget*100).toFixed(0)}%</b></div>
    <p>允许超限比例 ≤ {(s.config.risk_budget*100).toFixed(0)}%</p>
    <details><summary>单点与整程的统计方法</summary><p className="budget-scope"><b>地图按位置统计，预算按航线统计。</b>整程按实际航向{s.config.time_aware?'和预计抵达时间':'与起飞时刻的天气'}检查各航段。同一情景中，途中任一处超限就计入一次；沿途重复超限合并计数。</p></details>
    {percent!==undefined?<><p>本航线超限比例</p><div className="budget-reading"><strong>{(percent*100).toFixed(1)}<small>%</small></strong><span>{report?.meets_budget?'满足预算':'超出任务约束'}<small>{report?.failed_scenarios} / {report?.samples} 个情景超限</small></span></div>
      <progress aria-label="风险预算使用量" max={Math.max(s.config.risk_budget,.001)} value={Math.min(percent,Math.max(s.config.risk_budget,.001))}/>
      <p>任一航段出现风速、侧风、阵风、降水或能见度超限，即计为一个超限情景。</p></>:<p>{s.mission?.failures.budget??'生成航线后显示整程超限比例。'}</p>}
    {report?.factor_exceedance&&<div className="budget-factors">{Object.entries(report.factor_exceedance).map(([key,value])=><span key={key}>{({wind:'风',crosswind:'侧风',gust:'阵风',rain:'雨',visibility:'能见度'} as Record<string,string>)[key]}<b>{(value*100).toFixed(1)}%</b></span>)}</div>}
    <details><summary>天气更新与航线调整</summary><label className="budget-switch-cost">换线成本：折算为 {switchCost} 秒航时<input type="range" aria-label="路线切换代价" min="0" max="120" step="10" value={switchCost} onChange={e=>setSwitchCost(Number(e.target.value))}/></label><p>数值越大，越倾向保留仍满足约束的原航线。</p>
      <button className="quiet-button full" disabled={s.busy||!canUpdate} onClick={()=>void controller.stableUpdate(false,switchCost)}><RefreshCw size={15}/>检查更新后的剩余路线</button>
      {!canUpdate&&<p>{s.history.length?'选择更新后的航线，检查剩余航段。':'选择可行的风险预算路线后检查其剩余航段。'}</p>}
      {s.config.mode==='DEMO_SYNTHETIC'&&<button className="event-action full" disabled={s.busy||!canUpdate} onClick={()=>void controller.stableUpdate(true,switchCost)}>加入阵风事件并检查</button>}
      {s.decision&&<div className="stable-decision"><b>{actions[s.decision.action]}</b><p>{s.decision.reason}</p><small>更新前超限情景 {(s.decision.previous_exceedance*100).toFixed(1)}% → {s.decision.selected_exceedance===null?'无可行方案':(s.decision.selected_exceedance*100).toFixed(1)+'%'}</small></div>}
      {s.history.length>1&&<small>已评估 {s.history.length} 次 · 保持 {s.history.filter(d=>d.action==='keep').length} 次 · 调整 {s.history.filter(d=>d.action==='local'||d.action==='global').length} 次</small>}
    </details>
    <details><summary>模型设置与验证</summary>
      {s.config.mode!=='DEMO_SYNTHETIC'?<><p>天气误差模型：{MODEL_NAMES.weather}</p><p>降水模型：{MODEL_NAMES.precipitation}</p></>:<p>天气数据：模拟气象</p>}
      {s.config.uav_profile==='mavic3e_inspection'&&<p>降水上限：0 mm/h</p>}
      {s.mission?.metadata.observation&&<p>能见度观测：{s.mission.metadata.observation.station}，{(s.mission.metadata.observation.value/1000).toFixed(1)} km；采集于任务决策前 {s.mission.metadata.observation.age_minutes.toFixed(0)} 分钟。</p>}
      <a className="muted" href="http://127.0.0.1:8517/external_validation" target="_blank" rel="noreferrer">跨时段测试与模块贡献对比 ↗</a>
      {s.config.uav_profile==='mavic3e_inspection'&&<p><a className="muted" href="http://127.0.0.1:8517/precipitation_validation" target="_blank" rel="noreferrer">降水模型效果对比 ↗</a></p>}
    </details>
  </section>
}
