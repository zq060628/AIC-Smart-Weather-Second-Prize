import {useEffect,useRef,useState} from 'react'
import {ArrowRight,LoaderCircle,Sparkles,X} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {useAppStore} from '../store'
import {ALTITUDES,formatTime} from '../domain/mission'
import type {MissionController} from '../application/missionController'
import type {Candidate,OptimizationPreferences} from '../types'
export function OptimizationDialog({controller}:{controller:MissionController}) {
  const s=useAppStore(useShallow(s=>({open:s.optimizationOpen,result:s.optimization,busy:s.optimizing,error:s.error,config:s.config})))
  const dialog=useRef<HTMLDialogElement>(null)
  const [prefs,setPrefs]=useState<OptimizationPreferences>({horizon_hours:3,altitudes_m:[60,80,100,120],delay_penalty:.02,uncertainty_weight:1})
  const [selected,setSelected]=useState<Candidate|null>(null)
  useEffect(()=>{
    if(s.open){if(!dialog.current?.open)dialog.current?.showModal();setSelected(s.result?.best??null)}
    else dialog.current?.close()
  },[s.open,s.result])
  useEffect(()=>{useAppStore.setState({optimization:null});setSelected(null)},[prefs])
  const close=()=>useAppStore.setState({optimizationOpen:false})
  const departureLabel=(hour:number)=>hour===s.config.hour?'当前时刻':'延后 '+(hour-s.config.hour)+' 小时'
  const hours=[...new Set(s.result?.candidates.map(c=>c.hour)??[])]
  return <dialog ref={dialog} className="optimization-dialog" onCancel={close} aria-labelledby="optimization-title">
    <div className="dialog-heading"><div><span className="eyebrow">起飞方案比较</span><h2 id="optimization-title">比较起飞方案</h2><p>在允许的高度与时间内，比较风险、航时和等待代价。</p></div><button className="icon-button" aria-label="关闭方案比较" onClick={close}><X/></button></div>
    <div className="optimization-layout"><form className="optimization-form" onSubmit={e=>{e.preventDefault();void controller.optimize(prefs)}}>
      <fieldset disabled={s.busy}><legend>允许高度</legend><div className="altitude-checks">{ALTITUDES.map(alt=><label key={alt}><input type="checkbox" checked={prefs.altitudes_m.includes(alt)} onChange={e=>setPrefs({...prefs,altitudes_m:e.target.checked?[...prefs.altitudes_m,alt]:prefs.altitudes_m.filter(x=>x!==alt)})}/>{alt} m</label>)}</div></fieldset>
      <label>候选时间范围<select disabled={s.busy} value={prefs.horizon_hours} onChange={e=>setPrefs({...prefs,horizon_hours:Number(e.target.value)})}>{[1,2,3,6].map(v=><option key={v} value={v}>{v} 小时</option>)}</select></label>
      <label>每小时等待代价<input disabled={s.busy} type="number" min="0" max="1" step=".01" value={prefs.delay_penalty} onChange={e=>setPrefs({...prefs,delay_penalty:Number(e.target.value)})}/></label>
      {!s.config.budget_enabled&&<label>不确定性权重<input disabled={s.busy} type="number" min="0" max="10" step=".25" value={prefs.uncertainty_weight} onChange={e=>setPrefs({...prefs,uncertainty_weight:Number(e.target.value)})}/></label>}
      <button className="primary-button full" disabled={s.busy||!prefs.altitudes_m.length}>{s.busy?<LoaderCircle className="spin" size={17}/>:<Sparkles size={17}/>}比较候选方案</button>
      <p className="muted">沿用当前任务的起终点和飞行器。综合代价越低，排序越靠前。</p>
    </form><div className="optimization-results" aria-live="polite">
      {s.busy?<div className="empty-state"><LoaderCircle className="spin" size={30}/><h3>正在计算候选航线</h3><p>比较气象风险、可行高度与起飞窗口。</p></div>:s.result?<><div className="comparison-summary"><b>{s.result.feasible_count}<small> / {s.result.candidate_count} 方案可行</small></b><span>气象数据截止时刻 {formatTime(s.result.decision_time)}</span></div>
      <div className="candidate-matrix" style={{gridTemplateColumns:'60px repeat('+hours.length+', minmax(58px,1fr))'}}><span/>{hours.map(h=><span className="matrix-head" key={h}>{departureLabel(h)}</span>)}
        {[...new Set(s.result.candidates.map(c=>c.altitude_m))].sort((a,b)=>b-a).map(alt=><div className="matrix-row" key={alt}><span className="matrix-head">{alt} m</span>{hours.map(h=>{
          const c=s.result!.candidates.find(x=>x.hour===h&&x.altitude_m===alt)!
          const isSelected=selected?.hour===h&&selected?.altitude_m===alt
          return <button key={h} disabled={!c.feasible} aria-label={alt+'米 '+departureLabel(h)+' '+(c.feasible?'代价'+c.score?.toFixed(3):'不可行')} aria-pressed={isSelected} className={'candidate-cell '+(isSelected?'selected':'')} title={c.reason} onClick={()=>setSelected(c)}>{c.score?.toFixed(3)??'—'}<small>{s.result?.best?.hour===h&&s.result.best.altitude_m===alt?'推荐':c.feasible?'代价':'不可行'}</small></button>
        })}</div>)}</div>
      {selected?<section className="selected-candidate"><div><span className="eyebrow">已选方案</span><h3>{selected.altitude_m} m <span>· {departureLabel(selected.hour)}</span></h3><p>{formatTime(selected.valid_time)}</p></div><div className="option-metrics"><span>平均风险评分<b>{selected.expected_risk?.toFixed(3)}</b></span><span>预计航时<b>{((selected.duration_s??0)/60).toFixed(1)} min</b></span><span>能耗估计<b>{selected.energy_wh?.toFixed(1)} Wh</b></span></div><button className="primary-button" onClick={()=>controller.apply(selected)}>应用所选方案<ArrowRight size={16}/></button></section>:<p className="empty-state">所选高度和等待范围内无可行方案。可增加候选高度或延长等待时间。</p>}
      <p className="muted">{s.config.budget_enabled?'满足风险预算的方案按航时、能耗和等待成本排序。':'代价 = 平均风险评分 + 不确定性权重 × 不确定性暴露 + 每小时等待代价 × 等待小时。'}</p></>:<div className="empty-state"><Sparkles size={34}/><h3>尚未计算候选方案</h3><p>选择候选高度和等待时间，比较不同起飞方案。</p></div>}
      {s.error&&<p className="inline-error" role="alert">{s.error}</p>}
    </div></div>
  </dialog>
}
