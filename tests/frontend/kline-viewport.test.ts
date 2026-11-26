import { describe, expect, it } from 'vitest'
import {
  computeAutoViewport, isoDateFromTime, normalizeBars, spanDays, tickLabel, zoomRange,
} from '../../frontend/src/shared/components/klineViewport'

function bar(date: string, close = 10) {
  return { date, open: close, high: close + 1, low: close - 1, close, vol: 100, amount: 1000 }
}

describe('k-line viewport', () => {
  it('fits a normal window into the available width with a right margin', () => {
    const viewport = computeAutoViewport({ barCount: 60, width: 1000 })
    expect(viewport).not.toBeNull()
    expect(viewport?.showsAll).toBe(true)
    expect(viewport?.range.from).toBe(-3)
    expect(viewport?.range.to).toBe(63)
    expect(viewport?.barSpacing).toBeGreaterThan(14)
    expect(viewport?.barSpacing).toBeLessThan(17)
  })

  it('keeps long histories readable and shows the latest slice', () => {
    const viewport = computeAutoViewport({ barCount: 2000, width: 1000 })
    expect(viewport?.showsAll).toBe(false)
    expect(viewport?.barSpacing).toBe(3.5)
    expect(viewport?.range.to).toBe(2003)
    expect(viewport?.range.from).toBeCloseTo(2003 - 1000 / 3.5, 5)
  })

  it('centres a short series instead of stretching candles to the full width', () => {
    const viewport = computeAutoViewport({ barCount: 10, width: 1000 })
    expect(viewport?.showsAll).toBe(true)
    expect(viewport?.barSpacing).toBe(32)
    expect(viewport?.range.from).toBeLessThan(0)
    expect(viewport?.range.to).toBeGreaterThan(10)
    expect(viewport?.range.from + viewport?.range.to).toBeCloseTo(10, 5)
  })

  it('uses tighter limits for compact charts', () => {
    const viewport = computeAutoViewport({ barCount: 10, width: 1000, compact: true })
    expect(viewport?.barSpacing).toBe(14)
    expect(viewport?.rightOffset).toBe(1)
  })

  it('returns null for empty or unmeasured charts', () => {
    expect(computeAutoViewport({ barCount: 0, width: 1000 })).toBeNull()
    expect(computeAutoViewport({ barCount: 10, width: 0 })).toBeNull()
  })

  it('zooms around the centre of the viewport', () => {
    const zoomedIn = zoomRange({ from: 100, to: 200 }, 0.5)
    expect(zoomedIn).toEqual({ from: 125, to: 175 })
    const zoomedOut = zoomRange({ from: 100, to: 200 }, 1.5)
    expect(zoomedOut).toEqual({ from: 75, to: 225 })
  })
})

describe('k-line data normalization', () => {
  it('sorts, de-duplicates and rejects invalid OHLC rows', () => {
    const rows = normalizeBars([
      bar('2026-01-03'),
      { ...bar('2026-01-02'), high: 8, low: 9 },
      bar('2026-01-01'),
      { ...bar('2026-01-03', 12) },
    ])
    expect(rows.map(row => row.date)).toEqual(['2026-01-01', '2026-01-03'])
    expect(rows[1].close).toBe(12)
  })
})

describe('k-line axis labels', () => {
  it('uses month/day labels for a one-year window', () => {
    expect(tickLabel('2026-05-06', 180)).toBe('05-06')
  })

  it('uses year/month labels for a multi-year window', () => {
    expect(tickLabel('2026-05-06', 900)).toBe('2026-05')
  })

  it('keeps the full date for crosshair output', () => {
    expect(isoDateFromTime('2026-05-06')).toBe('2026-05-06')
    expect(isoDateFromTime(1778025600)).toBe('2026-05-06')
    expect(isoDateFromTime({ year: 2026, month: 5, day: 6 })).toBe('2026-05-06')
  })

  it('computes the data span in calendar days', () => {
    expect(spanDays('2026-01-01', '2026-12-31')).toBe(364)
    expect(spanDays('2026-01-01', '2026-01-01')).toBe(0)
  })
})
