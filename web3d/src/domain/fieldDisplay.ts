import type {RiskCell,RiskField,RiskLayer} from '../types'
import {scenarioColor,SCENARIO_GRADIENT} from './scenarioDisplay'

export const FIELD_GRADIENT=SCENARIO_GRADIENT
export const FIELD_SCALES:Record<RiskLayer,{key:keyof RiskCell;title:string;ceiling:number;validMax:number;ticks:string[];unit:string;digits:number;percent?:boolean}>={
  scenario:{key:'scenario_exceedance',title:'单点超限比例',ceiling:1,validMax:1,ticks:['0%','50%','100%'],unit:'%',digits:2,percent:true},
  rain_probability:{key:'rain_probability',title:'航程时段降水概率',ceiling:1,validMax:1,ticks:['0%','50%','100%'],unit:'%',digits:2,percent:true},
  risk:{key:'risk',title:'风险评分',ceiling:1,validMax:1,ticks:['0','0.5','1'],unit:'',digits:3},
  uncertainty:{key:'uncertainty',title:'风险标准差',ceiling:.25,validMax:.5,ticks:['0','0.125','≥0.25'],unit:'',digits:3},
  wind_speed:{key:'wind_speed',title:'风速',ceiling:15,validMax:Infinity,ticks:['0','7.5','≥15 m/s'],unit:' m/s',digits:2},
}
export function fieldValue(cell:Partial<RiskCell>,layer:RiskLayer):number|null {
  const value=cell[FIELD_SCALES[layer].key]
  return typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=FIELD_SCALES[layer].validMax?value:null
}
export function fieldColor(cell:Partial<RiskCell>,layer:RiskLayer):string {
  const value=fieldValue(cell,layer)
  return scenarioColor(value===null?null:Math.min(value/FIELD_SCALES[layer].ceiling,1))
}
export function fieldRange(field:RiskField|null,layer:RiskLayer):string {
  const spec=FIELD_SCALES[layer],values=(field?.cells??[]).map(c=>fieldValue(c,layer)).filter((v):v is number=>v!==null)
  if(!values.length)return layer==='scenario'?'暂无单点数据':'暂无有效数据'
  const format=(v:number)=>(v*(spec.percent?100:1)).toFixed(spec.digits)+spec.unit
  const missing=field!.cells.length-values.length,clipped=values.filter(v=>v>spec.ceiling).length
  return `范围 ${format(Math.min(...values))}～${format(Math.max(...values))}`+(missing?` · ${missing}点无数据`:'')+(clipped?` · ${clipped}点超过色标上限`:'')
}
