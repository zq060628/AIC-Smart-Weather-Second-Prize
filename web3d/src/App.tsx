import {lazy,Suspense} from 'react'
import {AlertCircle,LoaderCircle,X} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {useAppStore} from './store'
import {MODES} from './domain/mission'
import {useMissionController} from './application/useMissionController'
import {TopBar} from './components/TopBar'
import {RightPanel} from './components/RightPanel'
import {BottomTimeline} from './components/BottomTimeline'
import {MapChrome} from './components/MapChrome'
import {OptimizationDialog} from './components/OptimizationDialog'
import {SceneBoundary} from './components/SceneBoundary'
import {WeatherTimeline} from './components/WeatherTimeline'
const DigitalTwinScene=lazy(()=>import('./components/DigitalTwinScene').then(module=>({default:module.DigitalTwinScene})))
export default function App() {
  const controller=useMissionController()
  const s=useAppStore(useShallow(s=>({presentation:s.presentation,planning:s.planning,replanning:s.replanning,error:s.error,notice:s.notice,
    sceneReady:s.sceneReady,sceneError:s.sceneError,mission:s.mission})))
  return <main className={'app '+(s.presentation?'presentation-mode':'')}>
    <TopBar controller={controller}/>
    <section className="scene-shell" aria-label="三维任务地图">
      <SceneBoundary><Suspense fallback={<div className="scene-loading"><LoaderCircle className="spin"/><span>正在加载三维地图</span></div>}><DigitalTwinScene/></Suspense></SceneBoundary>
      <MapChrome/>
      {(s.planning||s.replanning)&&<div className="operation-toast" role="status"><LoaderCircle className="spin" size={17}/>{s.replanning?'正在更新气象与航线…':'正在生成任务航线…'}</div>}
      {s.error&&<div className="operation-toast error" role="alert"><AlertCircle size={18}/><span>{s.error}</span><button onClick={()=>controller.retry()}>重试</button></div>}
      {s.notice&&!s.error&&<div className="operation-toast notice" role="status"><span>{s.notice}</span>{s.notice.includes('任务已过期')&&<button onClick={()=>void controller.plan(false,true)}>重新生成航线</button>}<button aria-label="关闭提示" onClick={()=>useAppStore.setState({notice:null})}><X size={15}/></button></div>}
      {s.sceneError&&<div className="scene-fallback"><h3>三维地图加载失败</h3><p>{s.sceneError}</p><button onClick={()=>location.reload()}>重新加载</button></div>}
      <WeatherTimeline controller={controller}/><BottomTimeline/>
    </section>
    <RightPanel controller={controller}/>
    <footer><span><i className={s.sceneReady?'online':''}/>{s.sceneReady?'地图已加载':'正在加载地图'}</span><span>任务 {s.mission?.mission_id.slice(0,8).toUpperCase()??'—'}</span><span>{s.mission?MODES[s.mission.metadata.data_mode]:'等待规划'}</span></footer>
    <OptimizationDialog controller={controller}/>
  </main>
}
