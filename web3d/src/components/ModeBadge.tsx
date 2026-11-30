import type { DataMode } from '../types'

const labels: Record<DataMode, string> = {
  REAL_HISTORICAL: 'REAL · HISTORICAL', DEMO_SYNTHETIC: 'SYNTHETIC · DEMO', LIVE_FORECAST: 'LIVE · FORECAST'
}
export function ModeBadge({ mode }: { mode: DataMode }) {
  return <span className={`mode-badge ${mode.toLowerCase()}`} data-testid="mode-badge"><i />{labels[mode]}</span>
}
