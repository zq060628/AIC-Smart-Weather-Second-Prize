import {useAppStore} from '../store'
import {ArrowRight,SlidersHorizontal} from 'lucide-react'
import type {MissionConfig} from '../types'
import {ALTITUDES} from '../domain/mission'
import {MODEL_NAMES} from '../domain/models'
import type {MissionController} from '../application/missionController'
export function MissionSetup({config,busy,controller}:{config:MissionConfig;busy:boolean;controller:MissionController}) {
  const draft=useAppStore(s=>s.taskDraft)??config
  const setDraft=(taskDraft:MissionConfig)=>useAppStore.setState({taskDraft:JSON.stringify(taskDraft)===JSON.stringify(config)?null:taskDraft,weatherPlaying:false})
  const limit=draft.mode==='DEMO_SYNTHETIC'?24:20
  const dirty=JSON.stringify(draft)!==JSON.stringify(config)
  return <form className="task-form" onFocus={()=>useAppStore.setState({weatherPlaying:false})} onSubmit={event=>{event.preventDefault();if(busy)return;if(JSON.stringify(draft)===JSON.stringify(config))void controller.plan(false,true);else controller.configure(draft,{revealResult:true})}}>
    <div className="section-title"><span>任务配置</span>{dirty?<small style={{color:'var(--amber)'}}>修改待应用</small>:<SlidersHorizontal size={16}/>}</div>
    <label className="check-label"><input type="checkbox" checked={draft.budget_enabled} onChange={e=>setDraft({...draft,budget_enabled:e.target.checked})}/>启用整程风险预算规划</label>
    {draft.budget_enabled&&<div className="budget-settings">
      {draft.mode!=='DEMO_SYNTHETIC'?<dl className="active-models"><div><dt>天气误差模型</dt><dd>{MODEL_NAMES.weather}</dd></div><div><dt>降水模型</dt><dd>{MODEL_NAMES.precipitation}</dd></div></dl>:<p className="muted">天气数据：模拟气象</p>}
      {draft.mode!=='DEMO_SYNTHETIC'&&<label className="check-label"><input type="checkbox" checked={draft.observation_assist} onChange={e=>setDraft({...draft,observation_assist:e.target.checked})}/>使用起飞前站点能见度观测</label>}
      <label>允许超限比例 <b>{(draft.risk_budget*100).toFixed(0)}%</b><input aria-label="允许超限比例" type="range" min="0" max=".5" step=".01" value={draft.risk_budget} onChange={e=>setDraft({...draft,risk_budget:Number(e.target.value)})}/></label>
      <p className="muted">在全部天气情景中，整条航线出现任一气象超限的情景占比上限。</p>
      <div className="input-pair"><label>最长航时（分钟）<input type="number" min="5" max="120" step=".5" value={draft.max_duration_minutes} onChange={e=>setDraft({...draft,max_duration_minutes:Number(e.target.value)})}/></label><label>可用能量（Wh）<input type="number" min="5" max="2000" step=".1" value={draft.max_energy_wh} onChange={e=>setDraft({...draft,max_energy_wh:Number(e.target.value)})}/></label></div>
      <label className="check-label"><input type="checkbox" checked={draft.time_aware} onChange={e=>setDraft({...draft,time_aware:e.target.checked})}/>按航段预计到达时间读取天气</label>
      <label>单次最大转向<select value={draft.max_turn_deg} onChange={e=>setDraft({...draft,max_turn_deg:Number(e.target.value) as MissionConfig['max_turn_deg']})}>{[45,90,135,180].map(value=><option key={value} value={value}>{value}°</option>)}</select></label>
    </div>}
    {dirty&&<p className="muted" role="status">点击“生成任务航线”后，地图将使用新的参数。</p>}
    <label>飞行器<select value={draft.uav_profile} onChange={e=>setDraft({...draft,uav_profile:e.target.value as MissionConfig['uav_profile'],...(e.target.value==='mavic3e_inspection'?{max_duration_minutes:31.5,max_energy_wh:53.9}:{})})}><option value="demo_quad">四旋翼 · 12 m/s</option><option value="demo_inspection">巡检机 · 15 m/s</option><option value="mavic3e_inspection">DJI Mavic 3E · 巡检转场</option></select></label>
    {draft.uav_profile==='mavic3e_inspection'&&<p className="muted">电池 77 Wh，抗风能力 12 m/s。巡检默认预留 30% 电量，可用能量 53.9 Wh，最长航时 31.5 分钟。<a href="https://enterprise.dji.com/mavic-3-enterprise/specs" target="_blank" rel="noreferrer">查看机型规格</a></p>}
    <button type="button" className="quiet-button full" onClick={()=>setDraft({...draft,uav_profile:'mavic3e_inspection',start:{row:6,col:6},goal:{row:14,col:14},max_duration_minutes:31.5,max_energy_wh:53.9,budget_enabled:true,risk_budget:.1,scenario_model:'trajectory',precipitation_model:'hurdle',observation_assist:true})}>应用园区巡检转场任务</button>
    <fieldset><legend>飞行高度</legend><div className="choice-row">{ALTITUDES.map(alt=><button type="button" key={alt} aria-pressed={draft.altitude_m===alt} onClick={()=>setDraft({...draft,altitude_m:alt})}>{alt}<small>m</small></button>)}</div></fieldset>
    {draft.mode!=='DEMO_SYNTHETIC'&&<fieldset className="spatial-model-choice"><legend>规划风场</legend><div className="choice-row">
      <button type="button" aria-pressed={!draft.spatial_weather} onClick={()=>setDraft({...draft,spatial_weather:false})}>区域预报</button>
      <button type="button" aria-pressed={draft.spatial_weather} onClick={()=>setDraft({...draft,spatial_weather:true})}>地形修正风场</button>
    </div><p className="muted">{draft.spatial_weather?'用地形、地表和建筑特征修正区域风场。':'将区域天气预报插值到任务网格。'}</p></fieldset>}
    {draft.mode==='DEMO_SYNTHETIC'&&<label>起飞时刻 <span className="label-value">模拟开始后 {draft.hour} 小时</span><input aria-label="起飞时刻" type="range" min="0" max="47" value={draft.hour} onChange={e=>setDraft({...draft,hour:Number(e.target.value)})}/><span className="range-labels"><span>起始时刻</span><span>未来47小时</span></span></label>}
    <div className="endpoints">{(['start','goal'] as const).map(key=><fieldset key={key}><legend>{key==='start'?'起点网格':'终点网格'}</legend><div className="input-pair">{(['row','col'] as const).map(axis=><label key={axis}>{axis==='row'?'行':'列'}<input type="number" min="0" max={limit} required value={draft[key][axis]} onChange={e=>setDraft({...draft,[key]:{...draft[key],[axis]:Number(e.target.value)}})}/></label>)}</div></fieldset>)}</div>
    <details><summary>规划参数</summary><div className="advanced-fields">
      <label>风险权重<input type="number" min="0" max="20" step=".5" value={draft.risk_weight} onChange={e=>setDraft({...draft,risk_weight:Number(e.target.value)})}/></label>
      <label>不确定性权重<input type="number" min="0" max="20" step=".5" value={draft.uncertainty_weight} onChange={e=>setDraft({...draft,uncertainty_weight:Number(e.target.value)})}/></label>
      {draft.mode==='REAL_HISTORICAL'&&<label className="check-label"><input type="checkbox" checked={draft.optimized} onChange={e=>setDraft({...draft,optimized:e.target.checked})}/>气象校正与机型限制</label>}
    </div></details>
    <button className="primary-button full" disabled={busy} type="submit">{busy?'正在计算…':'生成任务航线'}<ArrowRight size={17}/></button>
  </form>
}
