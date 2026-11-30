import {Pause,Play,RotateCcw} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {useAppStore} from '../store'
import {activeRoute,ROUTE_NAMES} from '../domain/mission'
export function BottomTimeline() {
  const s=useAppStore(useShallow(s=>({mission:s.mission,replanned:s.replanned,selected:s.selectedRoute,progress:s.progress,playing:s.playing,speed:s.speed,ready:s.sceneReady,seekRevision:s.seekRevision,busy:s.planning||s.replanning,error:s.error})))
  const route=activeRoute(s.mission,s.replanned,s.selected)
  const seconds=Math.round((route?.duration_s??0)*s.progress)
  const clock=(n:number)=>String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0')
  const unavailable=!route?.feasible||route.coordinates.length<2||route.duration_s<=0||s.busy||!!s.error
  function seek(value:number){useAppStore.setState({seekTarget:value,seekRevision:s.seekRevision+1,progress:value,weatherPlaying:false})}
  return <div className="playback-bar">
    <button className="play-button" disabled={unavailable||!s.ready} aria-label={s.playing?'暂停飞行回放':'播放飞行回放'} onClick={()=>{if(s.progress>=1)seek(0);useAppStore.setState(state=>({playing:!s.playing,weatherPlaying:false,visibleRoutes:s.selected==='replanned'||s.playing?state.visibleRoutes:{...state.visibleRoutes,[s.selected]:true}}))}}>{s.playing?<Pause size={18}/>:<Play size={18}/>}</button>
    <div className="playback-label"><b>航线回放</b><span>{ROUTE_NAMES[s.selected]}</span></div>
    <button className="icon-button" aria-label="回到航线起点" disabled={unavailable} onClick={()=>{seek(0);useAppStore.setState({playing:false})}}><RotateCcw size={16}/></button>
    <span className="timecode">{clock(seconds)}</span>
    <input aria-label="飞行回放进度" type="range" min="0" max="1" step=".001" value={s.progress} disabled={unavailable} onChange={e=>seek(Number(e.target.value))}/>
    <span className="timecode duration">{clock(Math.round(route?.duration_s??0))}</span>
    <select aria-label="回放速度" value={s.speed} onChange={e=>useAppStore.setState({speed:Number(e.target.value)})}>{[1,6,18,36].map(v=><option key={v} value={v}>{v}×</option>)}</select>
  </div>
}
