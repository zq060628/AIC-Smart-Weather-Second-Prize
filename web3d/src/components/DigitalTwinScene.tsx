import {memo,useEffect,useRef} from 'react'
import {useShallow} from 'zustand/react/shallow'
import {useAppStore} from '../store'
import {SceneController} from '../scene/SceneController'
import {errorMessage} from '../domain/mission'
export const DigitalTwinScene=memo(function DigitalTwinScene() {
  const container=useRef<HTMLDivElement>(null),scene=useRef<SceneController|null>(null)
  const s=useAppStore(useShallow(s=>({mission:s.mission,risk:s.risk,selected:s.selectedRoute,replanned:s.replanned,
    riskLayer:s.riskLayer,showRisk:s.showRisk,showWind:s.showWind,showBuildings:s.showBuildings,visibleRoutes:s.visibleRoutes,
    cameraMode:s.cameraMode,cameraRevision:s.cameraRevision,playing:s.playing,speed:s.speed,
    seekRevision:s.seekRevision,seekTarget:s.seekTarget,selectedSegment:s.selectedSegment})))
  useEffect(()=>{
    try {
      scene.current=new SceneController(container.current!,{
        onSegment:index=>{const state=useAppStore.getState();if(!state.planning&&!state.replanning)useAppStore.setState({selectedSegment:index,panel:'analysis'})},
        onProgress:progress=>useAppStore.setState({progress,...(progress>=1?{playing:false}:{})}),
        onError:sceneError=>useAppStore.setState({sceneError,sceneReady:false,playing:false})
      })
      useAppStore.setState({sceneReady:true,sceneError:null})
    }catch(error){useAppStore.setState({sceneError:errorMessage(error),sceneReady:false})}
    return()=>{scene.current?.destroy();scene.current=null}
  },[])
  useEffect(()=>{
    scene.current?.setField(s.risk,s.mission?.metadata.altitude_m??80,s.riskLayer)
    if(container.current)container.current.dataset.fieldBuilds=String(scene.current?.fieldBuilds??0)
  },[s.risk,s.mission,s.riskLayer])
  useEffect(()=>{
    scene.current?.setRoutes(s.mission,s.selected,s.replanned)
    if(container.current)container.current.dataset.routeBuilds=String(scene.current?.routeBuilds??0)
  },[s.mission,s.selected,s.replanned])
  useEffect(()=>scene.current?.setVisibility(s.showRisk,s.showWind,s.showBuildings,s.selected==='replanned'?{direct:false,shortest:false,weather:false,robust:false,budget:false}:s.visibleRoutes,s.selected),[s.showRisk,s.showWind,s.showBuildings,s.visibleRoutes,s.mission,s.selected,s.replanned])
  useEffect(()=>scene.current?.setCamera(s.cameraMode),[s.cameraMode,s.cameraRevision,s.mission,s.replanned,s.selected])
  useEffect(()=>scene.current?.setPlayback(s.playing,s.speed),[s.playing,s.speed,s.mission,s.selected,s.replanned])
  useEffect(()=>{if(s.seekRevision)scene.current?.seek(s.seekTarget)},[s.seekRevision,s.seekTarget])
  useEffect(()=>scene.current?.highlight(s.selectedSegment),[s.selectedSegment])
  return <div className="cesium-host" ref={container} data-testid="cesium-scene"/>
})
