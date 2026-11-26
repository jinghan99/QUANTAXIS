import { describe, expect, it } from 'vitest'
import {
  CHAN_INDICATORS, DEFAULT_MA_PERIODS, MA_COLORS, MA_PERIOD_OPTIONS, MA_PRESETS, SUB_INDICATORS,
  defaultPreferences, missingMaPeriods, normalizeMaPeriods, parsePreferences,
  samePeriods, serializePreferences,
} from '../../frontend/src/shared/components/indicatorCatalog'

describe('indicator catalog', () => {
  it('exposes fixed moving-average options, presets and colors', () => {
    expect(MA_PERIOD_OPTIONS).toEqual([5, 10, 20, 60, 120, 250])
    expect(DEFAULT_MA_PERIODS).toEqual([5, 10, 20, 60])
    expect(MA_PRESETS.map(preset => preset.id)).toEqual(['short', 'medium', 'long', 'all'])
    for (const period of MA_PERIOD_OPTIONS) expect(MA_COLORS[period]).toMatch(/^#[0-9a-f]{6}$/i)
    expect(SUB_INDICATORS.map(item => item.key)).toEqual(['VOL', 'MACD', 'RSI', 'KDJ', 'ATR'])
    expect(CHAN_INDICATORS.map(item => item.key)).toEqual(['FX', 'BI', 'XD', 'ZS', 'SIGNALS'])
  })

  it('normalizes periods to known values, deduplicated and sorted', () => {
    expect(normalizeMaPeriods([60, 5, 5, 999, '20', null, 10.5])).toEqual([5, 20, 60])
    expect(normalizeMaPeriods(undefined)).toEqual([])
    expect(normalizeMaPeriods([0, -5, 7])).toEqual([])
  })

  it('compares period sets regardless of order', () => {
    expect(samePeriods([5, 10, 20], [20, 5, 10])).toBe(true)
    expect(samePeriods([5, 10, 20], [5, 10, 60])).toBe(false)
    expect(samePeriods([], [])).toBe(true)
  })

  it('lists periods that the loaded bars cannot satisfy', () => {
    expect(missingMaPeriods([5, 60, 250], 60)).toEqual([250])
    expect(missingMaPeriods([5, 60, 250], 300)).toEqual([])
    expect(missingMaPeriods([5], 0)).toEqual([5])
  })

  it('parses valid preferences and falls back on corrupt data', () => {
    const fallback = defaultPreferences()
    expect(parsePreferences(null, fallback)).toEqual(fallback)
    expect(parsePreferences('not-json', fallback)).toEqual(fallback)
    expect(parsePreferences(JSON.stringify({ version: 99 }), fallback)).toEqual(fallback)

    const parsed = parsePreferences(JSON.stringify({
      version: 1, maPeriods: [60, 5, 999], boll: true, vol: false,
      macd: true, rsi: false, kdj: true,
    }), fallback)
    expect(parsed.version).toBe(2)
    expect(parsed.maPeriods).toEqual([5, 60])
    expect(parsed.boll).toBe(false)
    expect(parsed.vol).toBe(false)
    expect(parsed.macd).toBe(true)
    expect(parsed.kdj).toBe(true)
    // v1/v2 都没有 ATR 字段：缺省关闭，不猜测用户意图。
    expect(parsed.atr).toBe(false)
    // v1 没有缠论字段：迁移后保留旧选择，缠论结构默认关闭。
    expect(parsed.chan).toEqual({
      fx: false, bi: false, xd: false, zs: false, signals: false,
    })
  })

  it('keeps BOLL available when moving averages are explicitly disabled', () => {
    const parsed = parsePreferences(JSON.stringify({
      version: 1, maPeriods: [], boll: true, vol: true,
      macd: false, rsi: false, kdj: false,
    }))
    expect(parsed.maPeriods).toEqual([])
    expect(parsed.boll).toBe(true)
  })

  it('keeps ATR preference when it is explicitly enabled', () => {
    const parsed = parsePreferences(JSON.stringify({
      version: 2, maPeriods: [5], boll: false, vol: true,
      macd: false, rsi: false, kdj: false, atr: true,
      chan: { fx: false, bi: false, xd: false, zs: false, signals: false },
    }))
    expect(parsed.atr).toBe(true)
  })

  it('serializes a normalized, versioned payload', () => {
    const payload = serializePreferences({
      version: 2, maPeriods: [250, 5, 5], boll: false, vol: true,
      macd: false, rsi: true, kdj: false, atr: true,
      chan: { fx: false, bi: true, xd: false, zs: true, signals: false },
    })
    expect(JSON.parse(payload)).toEqual({
      version: 2, maPeriods: [5, 250], boll: false, vol: true,
      macd: false, rsi: true, kdj: false, atr: true,
      chan: { fx: false, bi: true, xd: false, zs: true, signals: false },
    })
  })
})
