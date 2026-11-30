import type {MissionConfig,MissionResult,RouteData,RouteSelection,Coordinate,Metadata} from '../types'
import {WORKBENCH_MODELS} from './models'
export function windFieldLabel(metadata?:Metadata|null){
  return metadata?.spatial_weather||metadata?.spatial_model_label==='地形修正估计'?'地形修正风场':metadata?.spatial_model_label??'区域预报'
}
export function decisionNotes(reasons:string[]=[]){
  return reasons.filter(reason=>reason!=='机型参数尚未经过真实设备标定；结果用于研究原型').map(reason=>
    reason.replace('预报能见度为 10000 m 假设，无法据此确认能见度条件','能见度输入：10 km（模型默认值）')
      .replace('局地风场为模型辅助实验，缺少独立局地观测','局地风场来源：模型计算')
      .replace('超出所选演示机型阈值：','超限项目：'))
}
export const ROUTE_NAMES={direct:'直飞对照',shortest:'最短路径',weather:'气象优化',robust:'稳健规划',budget:'风险预算',replanned:'更新路线'}
export const MODES={REAL_HISTORICAL:'历史回放',DEMO_SYNTHETIC:'模拟演示',LIVE_FORECAST:'实时预报'} as const
export const ALTITUDES=[60,80,100,120]
export function initialConfig(search=''):MissionConfig {
  const p=new URLSearchParams(search),mode=p.get('mode') as MissionConfig['mode']
  const altitude=Number(p.get('altitude')??80),hour=Number(p.get('hour')??0)
  const selectedMode=Object.hasOwn(MODES,mode)?mode:'REAL_HISTORICAL'
  const number=(key:string,fallback:number,low:number,high:number)=>{const raw=p.get(key),v=raw===null?fallback:Number(raw);return Number.isFinite(v)&&v>=low&&v<=high?v:fallback}
  const limit=selectedMode==='DEMO_SYNTHETIC'?24:20
  const node=(key:string,fallback:number)=>{const n=number(key,fallback,0,limit);return Number.isInteger(n)?n:fallback}
  const turn=number('turn',90,45,180)
  const decision=p.get('decision_time')
  return {mode:selectedMode,altitude_m:ALTITUDES.includes(altitude)?altitude:80,
    ...(selectedMode==='REAL_HISTORICAL'&&decision&&/(Z|[+-]\d{2}:\d{2})$/.test(decision)&&Number.isFinite(Date.parse(decision))?{decision_time:decision}:{}),
    ...WORKBENCH_MODELS,observation_assist:p.get('observations')!=='0',
    budget_enabled:p.get('policy')!=='weighted',risk_budget:number('budget',.10,0,.5),scenario_samples:256,time_aware:p.get('timed')!=='0',max_duration_minutes:number('duration',60,5,120),max_energy_wh:number('energy',240,5,2000),max_turn_deg:([45,90,135,180].includes(turn)?turn:90) as MissionConfig['max_turn_deg'],
    hour:Number.isInteger(hour)&&hour>=0&&hour<=(selectedMode==='REAL_HISTORICAL'?8760:47)?hour:0,uav_profile:p.get('profile')==='mavic3e_inspection'?'mavic3e_inspection':p.get('profile')==='demo_inspection'?'demo_inspection':'demo_quad',optimized:true,
    spatial_weather:p.get('spatial')!=='regional',risk_weight:6,uncertainty_weight:4,start:{row:node('start_r',2),col:node('start_c',2)},goal:{row:node('goal_r',selectedMode==='DEMO_SYNTHETIC'?22:18),col:node('goal_c',selectedMode==='DEMO_SYNTHETIC'?22:18)}}
}
export function chooseRoute(mission:MissionResult,preferred:RouteSelection):RouteSelection {
  if(preferred==='budget'&&(mission.request?.budget_enabled||mission.routes.budget||mission.failures.budget))return 'budget'
  if(preferred!=='replanned'&&mission.routes[preferred]?.feasible)return preferred
  return (['robust','weather','shortest'] as const).find(k=>mission.routes[k]?.feasible)
    ?? (preferred==='replanned'?'robust':preferred)
}
export function weatherChange(previous:MissionResult|null,next:MissionResult,selected:RouteSelection) {
  const route=activeRoute(next,null,selected)
  if(!route?.feasible)return '当前时刻无可行航线 · 可调整高度或起飞时刻'
  const before=activeRoute(previous,null,selected)
  if(!before?.feasible)return ROUTE_NAMES[selected]+' · 已生成可行航线'
  const same=before.path_hash===route.path_hash
  return (same?'路径保持':'路径更新')+' · '+(before.distance_m/1000).toFixed(2)+' → '+(route.distance_m/1000).toFixed(2)+' km · 风险 '+before.expected_risk.toFixed(3)+' → '+route.expected_risk.toFixed(3)
}
export function activeRoute(mission:MissionResult|null,replanned:RouteData|null,selected:RouteSelection) {
  return selected==='replanned'?replanned:mission?.routes[selected]??null
}
export function routeFractions(points:Coordinate[]) {
  const last=points.at(-1)?.arrival_s
  if(last&&points.every(p=>p.arrival_s!==undefined))return points.map(p=>p.arrival_s!/last)
  const distances=[0]
  for(let i=1;i<points.length;i++) {
    const a=points[i-1],b=points[i],dx=(b.longitude-a.longitude)*Math.cos((a.latitude+b.latitude)*Math.PI/360)
    distances.push(distances[i-1]+Math.hypot(dx,b.latitude-a.latitude))
  }
  const length=distances.at(-1)??0
  return distances.map(d=>length?d/length:0)
}
export function windDestination(lat:number,lon:number,fromDegrees:number,length:number) {
  const to=(fromDegrees+180)*Math.PI/180
  return {latitude:lat+Math.cos(to)*length/111320,longitude:lon+Math.sin(to)*length/(111320*Math.cos(lat*Math.PI/180))}
}
export function errorMessage(error:unknown){return error instanceof Error?error.message:String(error)}
export function formatTime(value:string|null|undefined) {
  return value?new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})+' 北京时间':'模拟时刻'
}
