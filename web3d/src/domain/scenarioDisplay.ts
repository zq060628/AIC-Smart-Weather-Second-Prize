import type {RiskField} from '../types'

// Absolute probability scale, independent of the whole-route budget.
export const SCENARIO_GRADIENT='linear-gradient(90deg, rgb(35,183,155), rgb(246,186,81), rgb(239,104,83))'
export function validScenarioRatio(value:unknown):value is number {
  return typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=1
}
export function scenarioColor(value:unknown):string {
  if(!validScenarioRatio(value))return 'rgba(128,145,157,0.45)'
  const a=value<=.5?[35,183,155]:[246,186,81]
  const b=value<=.5?[246,186,81]:[239,104,83]
  const t=value<=.5?value*2:(value-.5)*2
  return `rgba(${a.map((v,i)=>Math.round(v+(b[i]-v)*t)).join(',')},0.45)`
}
export function scenarioRange(field:RiskField|null):string {
  const values=(field?.cells??[]).map(c=>c.scenario_exceedance).filter(validScenarioRatio)
  if(!values.length)return '暂无单点数据'
  const range=`范围 ${(Math.min(...values)*100).toFixed(2)}%～${(Math.max(...values)*100).toFixed(2)}%`
  const missing=field!.cells.length-values.length
  return range+(missing?` · ${missing}点无数据`:'')
}
