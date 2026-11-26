/** ChanVPA 图表契约 → 共享 KlineChart 契约（纯映射，便于单测）。 */
import type { Bar } from '../../../api/market'
import type { ChanLayers, ChartMarker } from '../../../shared/components/chartTypes'
import type { ChanVpaChart } from '../../../api/strategies/chanvpa'

export function toChartBars(chart: ChanVpaChart | null | undefined): Bar[] {
  if (!chart) return []
  return chart.bars.map(bar => ({
    date: bar.date,
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    vol: bar.vol,
    amount: bar.amount,
  }))
}

export function toChanLayers(chart: ChanVpaChart | null | undefined): ChanLayers | null {
  if (!chart || !chart.chan) return null
  return {
    fx: chart.chan.fx,
    bi: chart.chan.bi,
    xd: chart.chan.xd,
    zs: chart.chan.zs,
    signals: chart.chan.signals,
    adjustment: chart.chan.adjustment ?? 'qfq',
    note: chart.chan.note,
  }
}

export function toChartMarkers(chart: ChanVpaChart | null | undefined): ChartMarker[] {
  if (!chart) return []
  const seen = new Set<string>()
  const markers: ChartMarker[] = []
  for (const event of chart.vpa.events) {
    const key = `${event.date}|${event.label}`
    if (seen.has(key)) continue
    seen.add(key)
    markers.push({ time: event.date, tone: event.tone, text: event.label })
  }
  return markers
}
