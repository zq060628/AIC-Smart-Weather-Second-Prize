import {WORKBENCH_MODELS} from './domain/models'
import type {DataMode,Explanation,MissionConfig,MissionResult,OptimizationPreferences,OptimizationResult,ReplanResult,RiskField,RouteMethod,WeatherTimeline,StableUpdateResult} from './types'
export async function request<T>(url:string,init:RequestInit={},signal?:AbortSignal):Promise<T> {
  const timeout=new AbortController(),abort=()=>timeout.abort(signal?.reason)
  if(signal?.aborted)abort();else signal?.addEventListener('abort',abort,{once:true})
  const timer=setTimeout(()=>timeout.abort(new Error('计算超时，请稍后重试')),180000)
  try {
    const response=await fetch(url,{...init,headers:{'Content-Type':'application/json',...init.headers},signal:timeout.signal})
    const body=(response.headers.get('content-type')??'').includes('json')?await response.json():null
    if(!response.ok) {
      if(response.status===404&&/^\/api\/(mission|risk|explain|route|weather\/field)/.test(url))throw new Error('任务已过期，重新生成航线后继续。')
      const detail=body?.detail
      throw new Error(typeof detail==='string'?detail:Array.isArray(detail)?detail.map(x=>[x.loc?.slice(1).join('.'),x.msg].join(' ')).join('；'):'服务请求失败（'+response.status+'）')
    }
    if(body===null)throw new Error('服务返回了非JSON内容，请检查API代理连接')
    return body as T
  }finally{clearTimeout(timer);signal?.removeEventListener('abort',abort)}
}
export const api={
  stableUpdate:(id:string,fraction:number,event:boolean,switchCost:number,signal?:AbortSignal)=>request<StableUpdateResult>('/api/mission/stable-update',{method:'POST',body:JSON.stringify({mission_id:id,current_fraction:Math.min(.99,fraction),event,switch_cost_s:switchCost})},signal),
  plan:(config:MissionConfig,signal?:AbortSignal,refresh=false)=>request<MissionResult>('/api/mission/plan',{method:'POST',body:JSON.stringify({...config,...WORKBENCH_MODELS,refresh_weather:refresh})},signal),
  timeline:(mode:Exclude<DataMode,'DEMO_SYNTHETIC'>,signal?:AbortSignal)=>request<WeatherTimeline>('/api/weather/timeline?mode='+mode,{},signal),
  risk:(id:string,signal?:AbortSignal)=>request<RiskField>('/api/risk/field?mission_id='+encodeURIComponent(id),{},signal),
  explain:(id:string,signal?:AbortSignal)=>request<Explanation>('/api/explain/'+encodeURIComponent(id),{},signal),
  optimize:(config:MissionConfig,prefs:OptimizationPreferences,signal?:AbortSignal)=>request<OptimizationResult>('/api/mission/optimize',{
    method:'POST',body:JSON.stringify({...prefs,...WORKBENCH_MODELS,route_risk_weight:config.risk_weight,route_uncertainty_weight:config.uncertainty_weight,observation_assist:config.observation_assist,budget_enabled:config.budget_enabled,risk_budget:config.risk_budget,scenario_samples:config.scenario_samples,time_aware:config.time_aware,max_duration_minutes:config.max_duration_minutes,max_energy_wh:config.max_energy_wh,max_turn_deg:config.max_turn_deg,spatial_weather:config.spatial_weather,start_hour:config.hour,start:config.start,goal:config.goal,uav_profile:config.uav_profile})},signal),
  replan:(id:string,method:Exclude<RouteMethod,'direct'|'budget'>,fraction:number,signal?:AbortSignal)=>request<ReplanResult>('/api/mission/replan',{
    method:'POST',body:JSON.stringify({mission_id:id,route_method:method,current_fraction:Math.min(.99,fraction)})},signal),
}
export type MissionApi=typeof api
