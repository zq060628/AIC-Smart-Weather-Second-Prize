import {Box,Camera,Compass,Layers,Wind} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {useAppStore} from '../store'
import {activeRoute,formatTime,ROUTE_NAMES,windFieldLabel} from '../domain/mission'
import type {CameraMode,RiskLayer} from '../types'
import {LayerGuide} from './LayerGuide'
import {FIELD_GRADIENT,FIELD_SCALES,fieldRange} from '../domain/fieldDisplay'
export function MapChrome() {
  const s=useAppStore(useShallow(s=>({mission:s.mission,risk:s.risk,replanned:s.replanned,selected:s.selectedRoute,showRisk:s.showRisk,showWind:s.showWind,showBuildings:s.showBuildings,
    cameraMode:s.cameraMode,cameraRevision:s.cameraRevision,riskLayer:s.riskLayer,config:s.config,eventMetadata:s.eventMetadata,layerHelpOpen:s.layerHelpOpen})))
  const route=activeRoute(s.mission,s.replanned,s.selected)
  const scale=FIELD_SCALES[s.riskLayer]
  const metadata=s.selected==='replanned'?s.eventMetadata??s.mission?.metadata:s.mission?.metadata
  const camera=(cameraMode:CameraMode)=>useAppStore.setState({cameraMode,cameraRevision:s.cameraRevision+1})
  return <>
    <div className="scene-title"><span className="eyebrow">杭州 · 低空航线规划</span><h1>低空气象任务态势</h1><p>{metadata?.forecast_valid_time?formatTime(metadata.forecast_valid_time):s.config.mode==='DEMO_SYNTHETIC'?'模拟时刻':'气象时间加载中'}<i/>固定高度 {metadata?.altitude_m??s.config.altitude_m} m{s.selected==='replanned'&&metadata?' · 天气已更新':''}</p>{s.mission&&s.config.mode!=='DEMO_SYNTHETIC'&&<span className="spatial-model-badge">{windFieldLabel(metadata)}</span>}</div>
    <div className="map-tools">
      <div className="tool-group" aria-label="地图视角">{([['overview','俯视',Compass],['follow','跟随',Camera],['free','自由',Box]] as const).map(([key,label,Icon])=><button key={key} title={label+'视角'} aria-label={label+'视角'} aria-pressed={s.cameraMode===key} onClick={()=>camera(key)}><Icon size={17}/><span>{label}</span></button>)}</div>
      <div className="tool-group" aria-label="地图图层">{([['showRisk','气象场',Layers],['showWind','风向',Wind],['showBuildings','示意建筑',Box]] as const).map(([key,label,Icon])=><button key={key} title={label} aria-pressed={s[key]} onClick={()=>useAppStore.setState({[key]:!s[key]})}><Icon size={17}/><span>{label}</span></button>)}</div>
      <select aria-label="气象场显示变量" aria-describedby={s.layerHelpOpen&&s.showRisk?"layer-guide-map layer-guide-panel":undefined} onPointerDown={()=>useAppStore.setState({layerHelpOpen:true})} onFocus={()=>useAppStore.setState({layerHelpOpen:true})} onBlur={()=>useAppStore.setState({layerHelpOpen:false})} onKeyDown={e=>{if(e.key==='Escape')useAppStore.setState({layerHelpOpen:false})}} value={s.riskLayer} onChange={e=>useAppStore.setState({riskLayer:e.target.value as RiskLayer,layerHelpOpen:true})}>{s.config.budget_enabled&&<option value="scenario">单点超限比例（航向{s.risk?.heading_deg??45}°）</option>}{s.config.budget_enabled&&s.config.scenario_model==='trajectory'&&s.config.precipitation_model==='hurdle'&&s.config.mode!=='DEMO_SYNTHETIC'&&<option value="rain_probability">航程时段降水概率</option>}<option value="risk">风险评分</option><option value="uncertainty">不确定性</option><option value="wind_speed">风速</option></select>
      {s.layerHelpOpen&&s.showRisk&&<LayerGuide layer={s.riskLayer} placement="map" timeAware={s.config.time_aware} heading={s.risk?.heading_deg??45} field={s.risk}/>}
    </div>
    <div className="map-bottom"><div className="map-legend field-legend"><b>{scale.title}</b><i style={{background:FIELD_GRADIENT}}/><span>{scale.ticks.map(tick=><em key={tick}>{tick}</em>)}</span><div className="field-range">{fieldRange(s.risk,s.riskLayer)}</div><small>风向箭头表示气流去向</small></div>
    {route&&<div className="map-telemetry"><span>{ROUTE_NAMES[s.selected]}<b>{(route.distance_m/1000).toFixed(2)} <small>km</small></b></span><span>预计航时<b>{(route.duration_s/60).toFixed(1)} <small>min</small></b></span><span>平均风险评分<b>{route.expected_risk.toFixed(3)}</b></span></div>}</div>
  </>
}
