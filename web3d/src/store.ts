import {create} from 'zustand'
import type {CameraMode,Explanation,MissionConfig,MissionResult,OptimizationResult,RiskField,RiskLayer,RouteData,RouteMethod,RouteSelection,StableDecision,Metadata} from './types'
import {initialConfig} from './domain/mission'
export interface AppState {
  config:MissionConfig;taskDraft:MissionConfig|null;mission:MissionResult|null;risk:RiskField|null;baseRisk:RiskField|null;eventRisk:RiskField|null;explanation:Explanation|null
  selectedRoute:RouteSelection;replanned:RouteData|null;selectedSegment:number|null
  planning:boolean;optimizing:boolean;replanning:boolean;explaining:boolean;error:string|null;notice:string|null
  optimization:OptimizationResult|null;optimizationOpen:boolean;panel:'task'|'routes'|'analysis';resultsRevision:number
  visibleRoutes:Record<RouteMethod,boolean>;showRisk:boolean;showWind:boolean;showBuildings:boolean;riskLayer:RiskLayer;layerHelpOpen:boolean
  cameraMode:CameraMode;cameraRevision:number;presentation:boolean;sceneReady:boolean;sceneError:string|null
  playing:boolean;speed:number;progress:number;seekRevision:number;seekTarget:number
  weatherPlaying:boolean;weatherStepSeconds:number;autoRefresh:boolean
  preferredRoute:RouteMethod;weatherChange:string|null
  stableDecision:StableDecision|null;stableHistory:StableDecision[];eventMetadata:Metadata|null
  set:(patch:Partial<AppState>)=>void
}
export const defaults=()=>({
  config:initialConfig(location.search),taskDraft:null,mission:null,risk:null,baseRisk:null,eventRisk:null,explanation:null,selectedRoute:'budget' as RouteSelection,replanned:null,selectedSegment:null,
  planning:false,optimizing:false,replanning:false,explaining:false,error:null,notice:null,optimization:null,optimizationOpen:false,panel:'task' as const,resultsRevision:0,
  visibleRoutes:{direct:true,shortest:true,weather:true,robust:true,budget:true},showRisk:true,showWind:true,showBuildings:false,riskLayer:(initialConfig(location.search).budget_enabled?'scenario':'risk') as RiskLayer,
  layerHelpOpen:false,cameraMode:'overview' as CameraMode,cameraRevision:0,presentation:false,sceneReady:false,sceneError:null,
  playing:false,speed:18,progress:0,seekRevision:0,seekTarget:0,
  weatherPlaying:false,weatherStepSeconds:3,autoRefresh:true,
  preferredRoute:'budget' as RouteMethod,weatherChange:null,stableDecision:null,stableHistory:[],eventMetadata:null,
})
export const useAppStore=create<AppState>(set=>({...defaults(),set}))
