export function Metric({ label, value, unit, tone }: { label: string; value: string | number; unit?: string; tone?: string }) {
  return <div className={`metric ${tone ?? ''}`}><span>{label}</span><strong>{value}<small>{unit}</small></strong></div>
}
