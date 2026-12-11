import { describe, expect, it } from 'vitest'
import { equityMetrics, periodChange, progressRatio } from '../../frontend/src/shared/utils/metrics'
import { DEFAULT_RANGE_PRESET, rangeFor, shiftDays, todayIso, isValidIsoDate } from '../../frontend/src/shared/utils/dates'

describe('equity metrics', () => {
  it('computes return, drawdown and endpoints', () => {
    const metrics = equityMetrics([100, 120, 90, 110])
    expect(metrics.points).toBe(4)
    expect(metrics.initial).toBe(100)
    expect(metrics.latest).toBe(110)
    expect(metrics.returnRatio).toBeCloseTo(0.1)
    expect(metrics.maxDrawdown).toBeCloseTo(-0.25)
    expect(metrics.peak).toBe(120)
    expect(metrics.trough).toBe(90)
  })

  it('returns empty metrics for missing series', () => {
    expect(equityMetrics([])).toEqual({
      points: 0, initial: null, latest: null, returnRatio: null,
      maxDrawdown: null, peak: null, trough: null,
    })
    expect(equityMetrics([Number.NaN]).points).toBe(0)
  })

  it('ignores non-finite values', () => {
    const metrics = equityMetrics([100, Number.POSITIVE_INFINITY, 105])
    expect(metrics.points).toBe(2)
    expect(metrics.latest).toBe(105)
  })
})

describe('period and progress helpers', () => {
  it('computes period change from first open to last close', () => {
    expect(periodChange([{ open: 10, close: 11 }, { open: 11, close: 12 }])).toBeCloseTo(0.2)
    expect(periodChange([])).toBeNull()
    expect(periodChange([{ open: 0, close: 1 }])).toBeNull()
  })

  it('clamps progress ratios', () => {
    expect(progressRatio(5, 10)).toBe(0.5)
    expect(progressRatio(20, 10)).toBe(1)
    expect(progressRatio(-1, 10)).toBe(0)
    expect(progressRatio(1, 0)).toBe(0)
  })
})

describe('date ranges', () => {
  it('shifts calendar days across month boundaries', () => {
    expect(shiftDays('2026-11-04', -30)).toBe('2026-10-05')
    expect(shiftDays('2026-01-01', -1)).toBe('2025-12-31')
  })

  it('builds presets and validates dates', () => {
    expect(rangeFor('YTD', '2026-11-04')).toEqual({ start: '2026-01-01', end: '2026-11-04' })
    expect(rangeFor('1M', '2026-11-04').start).toBe('2026-10-05')
    // 行情详情默认展示 1 年，避免只看到 3 个月的短窗口
    expect(DEFAULT_RANGE_PRESET).toBe('1Y')
    expect(rangeFor(DEFAULT_RANGE_PRESET, '2026-12-11')).toEqual(
      { start: '2025-12-11', end: '2026-12-11' })
    expect(isValidIsoDate('2026-11-04')).toBe(true)
    expect(isValidIsoDate('2026-13-04')).toBe(false)
    expect(isValidIsoDate('04/11/2026')).toBe(false)
    expect(todayIso()).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  })
})
