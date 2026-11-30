import {Activity,ArrowUpRight,CloudSun,Download,Route,SlidersHorizontal,Sparkles,TriangleAlert} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {useEffect,useRef} from 'react'
import {useAppStore} from '../store'
import type {MissionController} from '../application/missionController'
import {activeRoute,formatTime,ROUTE_NAMES,windFieldLabel,decisionNotes} from '../domain/mission'
import type {RouteMethod,RouteSelection} from '../types'
import {MissionSetup} from './MissionSetup'
import {RiskBars} from './RiskBars'
import {downloadJson,routeGeoJson} from '../domain/downloads'
import {BudgetPanel} from './BudgetPanel'
import {LayerGuide} from './LayerGuide'
export function RightPanel({controller}:{controller:MissionController}) {
  const scrollPanel=useRef<HTMLDivElement>(null)
  const s=useAppStore(useShallow(s=>({config:s.config,mission:s.mission,risk:s.risk,explanation:s.explanation,selectedRoute:s.selectedRoute,replanned:s.replanned,
    selectedSegment:s.selectedSegment,panel:s.panel,resultsRevision:s.resultsRevision,planning:s.planning,replanning:s.replanning,explaining:s.explaining,visibleRoutes:s.visibleRoutes,eventMetadata:s.eventMetadata,error:s.error,taskDraft:s.taskDraft,riskLayer:s.riskLayer,showRisk:s.showRisk,layerHelpOpen:s.layerHelpOpen})))
  const route=activeRoute(s.mission,s.replanned,s.selectedRoute),busy=s.planning||s.replanning
  useEffect(()=>{
    const panel=scrollPanel.current
    if(!panel)return
    const position=()=>{
      panel.scrollTop=0
      const heading=s.panel==='routes'?panel.querySelector<HTMLElement>('#route-results-title'):null
      if(heading){
        heading.focus({preventScroll:true})
        const bounds=heading.getBoundingClientRect()
        if(bounds.top<0||bounds.bottom>window.innerHeight)heading.scrollIntoView({block:'nearest'})
      }
    }
    position()
    // Finish after the browser has restored focus/scroll for the removed submit button.
    const frame=requestAnimationFrame(position)
    return()=>cancelAnimationFrame(frame)
  },[s.panel,s.resultsRevision])
  const segment=s.explanation?.segments?.find(x=>x.index===s.selectedSegment)??s.explanation?.highest_risk_segment
  const weather=s.risk?.cells.find(c=>c.row===s.config.start.row&&c.col===s.config.start.col)
  const metadata=s.selectedRoute==='replanned'?s.eventMetadata??s.mission?.metadata:s.mission?.metadata
  const select=(key:RouteSelection)=>void controller.select(key)
  return <aside className="right-panel">
    <div className="panel-heading-main"><div><span className="eyebrow">任务 / {s.mission?.mission_id.slice(0,6).toUpperCase()??'待生成'}</span><h2>任务控制</h2></div><span className="status-dot">{s.planning?'计算中':route?.feasible?'方案就绪':s.mission?'无可行航线':'待规划'}</span></div>
    <div className="panel-tabs" role="tablist" aria-label="任务面板">{([['task','任务',SlidersHorizontal],['routes','航线',Route],['analysis','解释',Activity]] as const).map(([key,label,Icon])=><button key={key} role="tab" aria-selected={s.panel===key} aria-controls="panel-content" onClick={()=>useAppStore.setState({panel:key})}><Icon size={15}/>{label}</button>)}</div>
    {s.layerHelpOpen&&s.showRisk&&<LayerGuide layer={s.riskLayer} placement="panel" timeAware={s.config.time_aware} heading={s.risk?.heading_deg??45} field={s.risk}/>}
    <div id="panel-content" className="panel-scroll" role="tabpanel" ref={scrollPanel}>
      {s.panel!=='routes'&&<BudgetPanel controller={controller}/>}
      {s.panel==='task'&&<>
        <MissionSetup config={s.config} busy={busy} controller={controller}/>
        {s.config.mode==='REAL_HISTORICAL'&&<button className="optimize-launch" disabled={busy||!!s.taskDraft} onClick={()=>useAppStore.setState({optimizationOpen:true,weatherPlaying:false,playing:false})}><Sparkles size={20}/><span><b>比较起飞方案</b><small>{s.taskDraft?'任务参数已修改，生成后可比较方案':'比较起飞时刻与飞行高度'}</small></span><ArrowUpRight size={19}/></button>}
        {weather&&<section className="weather-summary"><div className="section-title"><span><CloudSun size={16}/> 起点气象</span><small>{formatTime(metadata?.forecast_valid_time)}</small></div><div className="weather-grid">
          <div><span>风速</span><b>{weather.wind_speed.toFixed(1)}<small> m/s</small></b></div><div><span>阵风</span><b>{weather.gust.toFixed(1)}<small> m/s</small></b></div><div><span>降水</span><b>{weather.rain.toFixed(1)}<small> mm/h</small></b></div><div><span>能见度</span><b>{(weather.visibility/1000).toFixed(1)}<small> km</small></b></div>
        </div></section>}
      </>}
      {s.panel==='routes'&&<div className="route-results">
        <div className="section-title"><h3 id="route-results-title" tabIndex={-1}>航线结果 · 方案对比</h3><small>同一任务 · 同一气象输入</small></div>
        <p className="route-result-status" role="status">{busy?'正在计算当前任务…':!s.mission?'尚未生成任务航线':route?.feasible?'计算完成 · 已选中'+ROUTE_NAMES[s.selectedRoute]+'方案':'计算完成 · 当前约束下未找到可行的'+ROUTE_NAMES[s.selectedRoute]+'航线'}</p>
        <button type="button" className="quiet-button full result-edit-task" onClick={()=>useAppStore.setState({panel:'task'})}><SlidersHorizontal size={15}/>调整任务参数</button>
        {(['budget','direct','shortest','weather','robust'] as RouteMethod[]).filter(key=>key!=='budget'||s.config.budget_enabled).map(key=>{
          const candidate=s.mission?.routes[key]
          return <div className={'route-row '+(s.selectedRoute===key?'selected':'')} key={key}>
            <button className="route-select" disabled={!candidate||busy} aria-pressed={s.selectedRoute===key} onClick={()=>select(key)}><i className={'route-color '+key}/><span><b>{ROUTE_NAMES[key]}</b><small>{candidate?candidate.feasible?'已生成':candidate.failure_reason:s.mission?.failures[key]??'等待计算'}</small></span>{candidate&&<strong>{candidate.expected_risk.toFixed(3)}<small>风险评分</small></strong>}</button>
            {candidate&&<div className="route-detail"><span>{(candidate.distance_m/1000).toFixed(2)} km</span><span>{(candidate.duration_s/60).toFixed(1)} min</span><label><input type="checkbox" aria-label={'显示'+ROUTE_NAMES[key]} disabled={s.selectedRoute==='replanned'} checked={s.selectedRoute!=='replanned'&&s.visibleRoutes[key]} onChange={e=>useAppStore.setState({visibleRoutes:{...s.visibleRoutes,[key]:e.target.checked}})}/>显示</label></div>}
          </div>
        })}
        {s.replanned&&<button disabled={busy} className={'updated-route '+(s.selectedRoute==='replanned'?'selected':'')} onClick={()=>select('replanned')}>查看天气更新后的路线<ArrowUpRight size={16}/></button>}
        {route&&<><div className="metric-strip"><div><span>能耗估计</span><b>{route.energy_wh.toFixed(1)}<small> Wh</small></b></div><div><span>风险评分区间</span><b>{route.risk_interval.map(x=>x.toFixed(2)).join(' – ')}</b></div></div>
          <button className="quiet-button full" disabled={busy||!!s.error||!route.feasible||!route.coordinates.length} onClick={()=>downloadJson(routeGeoJson(route,s.selectedRoute),'aeroweather-route.geojson')}><Download size={15}/>导出当前航线 GeoJSON</button></>}
        {s.config.mode==='DEMO_SYNTHETIC'&&<button className="event-action" disabled={busy||!route?.feasible||s.selectedRoute==='replanned'} onClick={()=>void controller.replan()}><TriangleAlert size={16}/>模拟天气变化并重规划</button>}
      </div>}
      {s.panel==='routes'&&<BudgetPanel controller={controller}/>}
      {s.panel==='analysis'&&<>
        {route?<><div className="risk-summary"><span>{ROUTE_NAMES[s.selectedRoute]} / 平均风险评分</span><strong>{route.expected_risk.toFixed(3)}</strong><div><span>标准差 ±{route.risk_std.toFixed(3)}</span><span>风险评分超标比例 {(route.risk_score_exceedance_frequency*100).toFixed(1)}%</span></div></div>
        <div className="section-title"><span>风险来源</span><small>五项气象因素</small></div>
        {s.explaining?<p className="muted">正在读取当前航线解释…</p>:s.explanation?<RiskBars values={s.explanation.contributions}/>:<p className="muted">航线分析加载失败，重新选择航线可重试。</p>}
        {segment&&<section className="segment-card"><div className="section-title"><span>{s.selectedSegment===null?'最高风险航段':'已选航段'} #{segment.index+1}</span><b>{segment.expected_risk.toFixed(3)}</b></div><div className="weather-grid">{segment.arrival_s!==undefined&&<><div><span>预计抵达</span><b>+{(segment.arrival_s/60).toFixed(1)} min</b></div><div><span>累计超限比例</span><b>{((segment.scenario_exceedance??0)*100).toFixed(1)}%</b></div></>}<div><span>侧风</span><b>{segment.crosswind_mps.toFixed(1)} m/s</b></div><div><span>航向</span><b>{segment.heading_deg.toFixed(0)}°</b></div><div><span>阵风</span><b>{segment.gust_mps.toFixed(1)} m/s</b></div><div><span>能见度</span><b>{(segment.visibility_m/1000).toFixed(1)} km</b></div></div></section>}
        <div className="segment-selector" aria-label="航段选择">{s.explanation?.segments.map(item=><button key={item.index} aria-pressed={s.selectedSegment===item.index} title={'航段'+(item.index+1)+' 风险'+item.expected_risk.toFixed(3)} style={{'--risk':item.expected_risk} as React.CSSProperties} onClick={()=>useAppStore.setState({selectedSegment:item.index})}>{item.index+1}</button>)}</div>
        <p className="muted">点击地图航段或编号，查看该航段的天气和风险。</p></>:<p className="empty-state">生成航线后查看风险分析。</p>}
      </>}
      {s.mission&&<details className="data-provenance"><summary>数据来源与模型</summary><dl><dt>预报时刻</dt><dd>{formatTime(metadata!.forecast_valid_time)}</dd>{s.mission.request?.decision_time&&<><dt>气象数据截止时刻</dt><dd>{formatTime(s.mission.request.decision_time)}</dd></>}<dt>来源</dt><dd>{metadata!.forecast_source}</dd><dt>模型版本</dt><dd>{metadata!.model_version}</dd><dt>规划风场</dt><dd>{windFieldLabel(metadata)}</dd>{metadata!.spatial_model_basis&&<><dt>空间修正依据</dt><dd>{metadata!.spatial_model_basis}</dd></>}<dt>数据版本</dt><dd>{metadata!.dataset_version}</dd></dl>{decisionNotes(route?.decision?.reasons).map(reason=><p key={reason}>{reason}</p>)}</details>}
    </div>
  </aside>
}
