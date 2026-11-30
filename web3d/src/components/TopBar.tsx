import {Download,Expand,Signal,LoaderCircle} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {useAppStore} from '../store'
import {MODES} from '../domain/mission'
import type {DataMode} from '../types'
import type {MissionController} from '../application/missionController'
import {downloadJson} from '../domain/downloads'
export function TopBar({controller}:{controller:MissionController}) {
  const s=useAppStore(useShallow(s=>({config:s.config,mission:s.mission,planning:s.planning||s.replanning,presentation:s.presentation,error:s.error,replanned:s.replanned,eventMetadata:s.eventMetadata,stableHistory:s.stableHistory,selected:s.selectedRoute})))
  function mode(mode:DataMode) {
    controller.switchMode(mode)
  }
  return <header className="topbar">
    <div className="brand"><div className="brand-mark"><img src="/brand/project-icon.svg" alt="智航云盾图标" width="38" height="38"/></div><div><b>智航云盾</b><span>低空任务工作台</span></div></div>
    <nav className="mode-tabs" aria-label="数据模式">{Object.entries(MODES).map(([key,label])=><button key={key} aria-pressed={s.config.mode===key} onClick={()=>mode(key as DataMode)}>{label}</button>)}</nav>
    <div className={'connection '+(s.error?'offline':'')} role="status">{s.planning?<LoaderCircle className="spin" size={15}/>:<Signal size={15}/>}<span>{s.planning?'任务计算中':s.error?'请求失败':s.mission?'计算完成':'连接中'}</span></div>
    <div className="top-actions"><button className="icon-button" title="演示视图" aria-label="切换演示视图" aria-pressed={s.presentation} onClick={()=>useAppStore.setState({presentation:!s.presentation})}><Expand size={18}/></button>
    <button className="quiet-button export-button" disabled={!s.mission||s.planning||!!s.error} onClick={()=>downloadJson({...s.mission,selected_route:s.selected,active_update:s.replanned,event_metadata:s.eventMetadata,stable_history:s.stableHistory},'aeroweather-mission.json')}><Download size={15}/>导出任务</button></div>
  </header>
}
