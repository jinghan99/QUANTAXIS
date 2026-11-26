import { describe, expect, it } from 'vitest'
import {
  toChanLayers, toChartBars, toChartMarkers,
} from '../../frontend/src/components/strategies/chanvpa/chartMapping'
import type { ChanVpaChart } from '../../frontend/src/api/strategies/chanvpa'

function chart(overrides: Partial<ChanVpaChart> = {}): ChanVpaChart {
  const base: ChanVpaChart = {
    status: 'available',
    bars: [
      { date: '2026-11-18', open: 10, high: 11, low: 9.5, close: 10.5, vol: 1000, amount: 10500 },
      { date: '2026-11-19', open: 10.5, high: 11.2, low: 10.2, close: 11, vol: 1200, amount: 13200 },
    ],
    chan: {
      fx: [{ dt: '2026-11-18 00:00:00', mark: 'G' }],
      bi: [{ sdt: '2026-11-18 00:00:00', edt: '2026-11-19 00:00:00', start: 10, end: 11 }],
      xd: [],
      zs: [{ sdt: '2026-11-18 00:00:00', edt: '2026-11-19 00:00:00', zg: 11, zd: 10 }],
      signals: [{ dt: '2026-11-19 00:00:00', direction: 1, text: 'B2' }],
      adjustment: 'qfq',
      note: '结构：前复权',
    },
    vpa: {
      events: [
        { date: '2026-11-18', index: 0, kind: 'absorption_strength', label: '承接', tone: 'up', direction: 'bullish', status: 'confirmed' },
        { date: '2026-11-18', index: 0, kind: 'absorption_strength', label: '承接', tone: 'up', direction: 'bullish', status: 'confirmed' },
        { date: '2026-11-19', index: 1, kind: 'downward_price_volume_confirmation', label: '供应', tone: 'down', direction: 'bearish', status: 'confirmed' },
      ],
      truncated: false,
    },
    meta: {
      schema_version: 1, price_basis: 'qfq', volume_unit: 'shares',
      bars: 2, first_date: '2026-11-18', last_date: '2026-11-19',
    },
  }
  return { ...base, ...overrides }
}

describe('chanvpa chart mapping', () => {
  it('maps bars with required fields', () => {
    const bars = toChartBars(chart())
    expect(bars).toHaveLength(2)
    expect(bars[1]).toEqual({
      date: '2026-11-19', open: 10.5, high: 11.2, low: 10.2, close: 11, vol: 1200, amount: 13200,
    })
    expect(toChartBars(null)).toEqual([])
  })

  it('maps chan layers and keeps adjustment basis', () => {
    const layers = toChanLayers(chart())
    expect(layers?.bi).toHaveLength(1)
    expect(layers?.zs?.[0].zg).toBe(11)
    expect(layers?.signals?.[0].text).toBe('B2')
    expect(layers?.adjustment).toBe('qfq')
    expect(toChanLayers(chart({ chan: null }))).toBeNull()
  })

  it('maps markers with deduplication by date and label', () => {
    const markers = toChartMarkers(chart())
    expect(markers).toEqual([
      { time: '2026-11-18', tone: 'up', text: '承接' },
      { time: '2026-11-19', tone: 'down', text: '供应' },
    ])
    expect(toChartMarkers(null)).toEqual([])
  })
})
