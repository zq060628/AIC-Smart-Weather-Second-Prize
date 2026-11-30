import {useEffect,useMemo} from 'react'
import {useAppStore} from '../store'
import {api} from '../api'
import {MissionController} from './missionController'
export function useMissionController() {
  const config=useAppStore(s=>s.config)
  const controller=useMemo(()=>new MissionController(useAppStore,api),[])
  useEffect(()=>{
    // Initial load and mode changes have no displayed mission yet. Weather
    // playback retains its previous snapshot and must not change the active tab.
    void controller.plan(false,!useAppStore.getState().mission)
    return()=>controller.cancel()
  },[controller,config])
  return controller
}
