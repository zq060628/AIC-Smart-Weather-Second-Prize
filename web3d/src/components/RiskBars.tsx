const names: Record<string,string> = { wind: '风速', crosswind: '侧风', gust: '阵风', rain: '降水', visibility: '能见度' }
export function RiskBars({ values }: { values: Record<string,number> }) {
  const max = Math.max(...Object.values(values), .001)
  return <div className="risk-bars">{Object.entries(values).map(([key,value]) => <div className="risk-bar" key={key}>
    <div><span>{names[key] ?? key}</span><b>{value.toFixed(3)}</b></div><i><em style={{width:`${value/max*100}%`}} /></i>
  </div>)}</div>
}
