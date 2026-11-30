import type {RiskLayer,RiskField} from '../types'
import {formatTime} from '../domain/mission'

const guides:Record<RiskLayer,{title:string;meaning:string;reading:string}>={
  scenario:{title:'单点超限比例',meaning:'',reading:'例如：256 个情景中 16 个超限，占 6.25%。色标固定为0～100%，不随整程预算变化；灰色表示无数据。'},
  rain_probability:{title:'航程时段降水概率',meaning:'各位置在当前航程所处的小时累计区间内，发生降水（含雨、阵雨和雪）的预测概率。',reading:'范围 0～100%。20% 表示该位置在这一小时内的预测降水概率。灰色表示无数据；后续小时在时间轴中查看。'},
  risk:{title:'风险评分',meaning:'风速、侧风、阵风、降水和能见度加权后的单点平均风险分，范围 0～1。',reading:'无量纲综合评分。分数越低，模型评估的气象风险越低。灰色表示无数据。'},
  uncertainty:{title:'不确定性',meaning:'天气误差情景下，单点风险评分的标准差，表示评分波动大小。',reading:'标准差越小，评分波动越小。色标0～0.25，超过0.25保持最深红色；实际值见范围。灰色表示无数据。'},
  wind_speed:{title:'风速',meaning:'当前时刻、飞行高度的预测平均风速；启用地形修正时显示修正值。',reading:'单位 m/s。色标0～15 m/s，超过15保持最深红色；实际值见范围。灰色表示无数据。侧风还取决于航向，阵风另行计算。'},
}

export function LayerGuide({layer,placement,timeAware=true,visible=true,heading=45,field}:{layer:RiskLayer;placement:'map'|'panel';timeAware?:boolean;visible?:boolean;heading?:number;field?:RiskField|null}) {
  const guide=guides[layer]
  return <section id={'layer-guide-'+placement} className={'layer-guide layer-guide-'+placement} aria-label="当前图层说明" aria-live="polite" aria-atomic="true">
    <div className="layer-guide-heading"><b>{guide.title}</b><span>{visible?'绿 → 红：数值升高':'气象场已隐藏'}</span></div>
    <p>{layer==='scenario'?`各位置在天气情景中出现任一气象超限的比例；按当前气象时刻、${heading}°参考航向评估。`:guide.meaning}</p><p className="layer-guide-reading">{guide.reading}</p>
    {(layer==='risk'||layer==='uncertainty')&&<p className="layer-guide-scope">参考航向{heading}°{field?.risk_samples?` · ${field.risk_samples}个${field.risk_basis==='joint_scenarios'?'联合情景':'快照采样'}`:''}。各航线按对应规划模型、实际航向和沿途位置汇总。</p>}
    {layer==='rain_probability'&&field?.rain_window_start&&field?.rain_window_end&&<p className="layer-guide-scope">累计时段：{formatTime(field.rain_window_start)} ～ {formatTime(field.rain_window_end)}</p>}
    {layer==='scenario'&&<p className="layer-guide-scope"><b>整程统计：</b>右侧预算按实际航向{timeAware?'和抵达时间':'与起飞时刻的天气'}检查整条航线。同一情景沿途多处超限，只计一次。</p>}
  </section>
}
