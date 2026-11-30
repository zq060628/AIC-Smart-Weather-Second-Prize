import {useEffect,useMemo,useRef,useState} from 'react'
import {CalendarDays,ChevronLeft,ChevronRight,Pause,Play,RefreshCw} from 'lucide-react'
import {useShallow} from 'zustand/react/shallow'
import {api} from '../api'
import {useAppStore} from '../store'
import type {MissionController} from '../application/missionController'
import type {WeatherTimeline as Timeline} from '../types'
import {beijingDate,beijingHour,frameOnDate,liveFrames} from '../domain/weatherTime'
import {errorMessage,formatTime} from '../domain/mission'

export function WeatherTimeline({controller}:{controller:MissionController}) {
  const s=useAppStore(useShallow(s=>({mode:s.config.mode,hour:s.config.hour,mission:s.mission,planning:s.planning||s.replanning,error:s.error,
    playing:s.weatherPlaying,seconds:s.weatherStepSeconds,auto:s.autoRefresh,change:s.weatherChange,eventMetadata:s.eventMetadata,selected:s.selectedRoute,
    interacting:s.playing||s.optimizationOpen||s.optimizing||!!s.taskDraft})))
  const [catalog,setCatalog]=useState<Timeline|null>(null),[error,setError]=useState<string|null>(null),[retry,setRetry]=useState(0)
  const dateInput=useRef<HTMLInputElement>(null)
  const [draftDate,setDraftDate]=useState<string|null>(null),[scrub,setScrub]=useState<number|null>(null)
  const historical=s.mode==='REAL_HISTORICAL'
  useEffect(()=>{
    setCatalog(null);setError(null)
    if(s.mode==='DEMO_SYNTHETIC')return
    const task=new AbortController()
    api.timeline(s.mode,task.signal).then(value=>{if(!task.signal.aborted)setCatalog(value)})
      .catch(error=>{if(!task.signal.aborted)setError(errorMessage(error))})
    return()=>task.abort()
  },[s.mode,retry])
  const frames=useMemo(()=>{
    if(!catalog||catalog.mode!==s.mode)return []
    const valid=(s.selected==='replanned'?s.eventMetadata:s.mission?.metadata)?.forecast_valid_time
    return !historical&&valid?liveFrames(valid,s.mission?.request?.hour??s.hour):catalog.frames
  },[catalog,s.mode,s.mission,s.hour,historical,s.eventMetadata,s.selected])
  const index=frames.findIndex(frame=>frame.hour===s.hour),current=frames[index]
  const dates=useMemo(()=>[...new Set(frames.map(frame=>beijingDate(frame.valid_time)))],[frames])
  const date=current?beijingDate(current.valid_time):''
  const dayFrames=frames.filter(frame=>beijingDate(frame.valid_time)===date)
  useEffect(()=>{setDraftDate(null);setScrub(null)},[s.hour,s.mode])
  useEffect(()=>{
    if(!historical||!s.playing||s.planning||s.error||!frames.length)return
    if(index<0||index===frames.length-1){useAppStore.setState({weatherPlaying:false});return}
    const timer=setTimeout(()=>controller.seekWeather(frames[index+1].hour,{revealResult:false}),s.seconds*1000)
    return()=>clearTimeout(timer)
  },[controller,frames,index,historical,s.playing,s.planning,s.error,s.seconds])
  useEffect(()=>{
    if(s.mode!=='LIVE_FORECAST'||!s.auto||s.planning||s.interacting||s.error)return
    const timer=setTimeout(()=>void controller.plan(true),300000)
    return()=>clearTimeout(timer)
  },[controller,s.mode,s.auto,s.planning,s.interacting,s.error,s.mission?.mission_id])
  if(s.mode==='DEMO_SYNTHETIC')return null
  function select(hour:number){useAppStore.setState({weatherPlaying:false});controller.seekWeather(hour)}
  function applyDate(){const frame=frameOnDate(frames,dateInput.current?.value??draftDate??date,current);if(frame){select(frame.hour);setDraftDate(null)}}
  function applyScrub(){if(scrub!==null&&!s.planning){const frame=frames[scrub];if(frame)select(frame.hour);setScrub(null)}}
  return <section className="weather-timeline" aria-label="气象时间轴">
    <div className="weather-time-heading"><span><CalendarDays size={15}/><b>{historical?'历史气象回放':'区域实时预报'}</b><small>北京时间</small></span>
      {!historical&&<label className="auto-refresh"><input type="checkbox" checked={s.auto} onChange={e=>useAppStore.setState({autoRefresh:e.target.checked})}/>每 5 分钟更新</label>}
      {historical&&<div className="timeline-presets">{catalog?.examples&&<select aria-label="典型气象时段" value="" disabled={s.planning} onChange={e=>select(Number(e.target.value))}><option value="" disabled>典型时段</option>{catalog.examples.map(example=><option key={example.hour} value={example.hour}>{example.label}</option>)}</select>}<small>{dates[0]} — {dates.at(-1)}</small></div>}
    </div>
    {error?<div role="alert" className="timeline-error">{error}<button onClick={()=>setRetry(n=>n+1)}>重试时间轴</button></div>:!frames.length?<p className="muted">正在读取可用时刻…</p>:<>
      <div className="weather-time-controls">
        {historical?<button className="play-button" disabled={!s.playing&&(s.planning||index<0||!!s.error)} aria-label={s.playing?'暂停气象回放':'播放气象回放'} onClick={()=>controller.toggleWeatherPlayback(frames[0].hour,index===frames.length-1)}>{s.playing?<Pause size={16}/>:<Play size={16}/>}</button>
          :<button className="icon-button" aria-label="立即刷新区域预报" disabled={s.planning} onClick={()=>void controller.plan(true,true)}><RefreshCw size={17} className={s.planning?'spin':''}/></button>}
        <button className="icon-button" aria-label="上一气象时刻" disabled={s.planning||index<=0} onClick={()=>select(frames[index-1].hour)}><ChevronLeft size={17}/></button>
        <input ref={dateInput} aria-label="气象日期" type="date" value={draftDate??date} min={dates[0]} max={dates.at(-1)} disabled={s.planning} onFocus={()=>useAppStore.setState({weatherPlaying:false})} onChange={e=>setDraftDate(e.target.value)} onKeyDown={e=>{if(e.key==='Enter')applyDate()}}/>
        <button className="date-apply" aria-label="应用气象日期" disabled={s.planning} onClick={applyDate}>定位</button>
        <select aria-label="气象时刻" value={s.hour} disabled={s.planning} onChange={e=>select(Number(e.target.value))}>{dayFrames.map(frame=><option key={frame.hour} value={frame.hour}>{beijingHour(frame.valid_time)}</option>)}</select>
        <button className="icon-button" aria-label="下一气象时刻" disabled={s.planning||index<0||index>=frames.length-1} onClick={()=>select(frames[index+1].hour)}><ChevronRight size={17}/></button>
        {historical?<select aria-label="气象回放速度" value={s.seconds} onChange={e=>useAppStore.setState({weatherStepSeconds:Number(e.target.value)})}><option value={1}>1 秒 / 帧</option><option value={3}>3 秒 / 帧</option><option value={6}>6 秒 / 帧</option></select>
          :<button className="timeline-now" disabled={s.planning} onClick={()=>controller.latestWeather()}>回到最新</button>}
      </div>
      <div className="weather-time-track"><span>{historical?'逐时回放':'48小时预报'}</span><input type="range" aria-label="气象时间进度" disabled={s.planning} min="0" max={frames.length-1} value={scrub??Math.max(0,index)} onChange={e=>{useAppStore.setState({weatherPlaying:false});setScrub(Number(e.target.value))}} onPointerUp={applyScrub} onKeyUp={applyScrub} onBlur={applyScrub}/><span>{(scrub??index)+1} / {frames.length}</span></div>
      <div className="weather-time-status" role="status"><span>{s.planning?'正在同步天气、风险与航线…':s.error?'更新失败，可重试；地图保留上次结果':s.change??'选择时刻后自动更新气象与航线'}</span>{!historical&&s.mission&&<span>{s.mission.metadata.sample_point_count??9} 个采样点 · 更新于 {formatTime((s.selected==='replanned'?s.eventMetadata:s.mission.metadata)?.retrieved_at)}</span>}</div>
    </>}
  </section>
}
