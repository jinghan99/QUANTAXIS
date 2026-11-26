/**
 * 缠论指标工具箱目录（纯数据 + 校验，不依赖 Vue/图表实例）。
 *
 * 与 K 线详情页 `shared/components/indicatorCatalog.ts` 保持同一套概念：
 * 版本化偏好、均线预设、固定周期集合、副图开关。
 * 差异：缠论多了「结构层」与「高级别中枢叠加」两组。
 */
import { MA_COLORS, MA_PRESETS, type MaPreset } from '../../../shared/components/indicatorCatalog'

export type ChanSubKey = 'VOL' | 'MACD' | 'ATR'

export interface ChanIndicatorPreferences {
  version: number
  maPeriods: number[]
  bi: boolean
  xd: boolean
  zs: boolean
  signals: boolean
  fx: boolean
  overlayW: boolean
  overlayM: boolean
  subs: ChanSubKey[]
}

export const CHAN_PREFERENCES_VERSION = 2
export const CHAN_PREF_KEY = 'qa.chan.indicators.v2'
export const CHAN_MA_OPTIONS = [5, 10, 20, 60, 120, 250] as const

export { MA_COLORS, MA_PRESETS }
export type { MaPreset }

/** 默认与整改前一致：笔/中枢/买卖点 + 周线中枢 + MA20/60 + 量 + MACD。 */
export const DEFAULT_CHAN_PREFERENCES: ChanIndicatorPreferences = {
  version: CHAN_PREFERENCES_VERSION,
  maPeriods: [20, 60],
  bi: true,
  xd: false,
  zs: true,
  signals: true,
  fx: false,
  overlayW: true,
  overlayM: false,
  subs: ['VOL', 'MACD'],
}

const MA_SET = new Set<number>(CHAN_MA_OPTIONS)
const SUB_SET = new Set<ChanSubKey>(['VOL', 'MACD', 'ATR'])

function bool(value: unknown, fallback: boolean): boolean {
  return typeof value === 'boolean' ? value : fallback
}

/** 解析并校验；版本不符/损坏/非法字段 → 回退默认（不猜测用户意图）。 */
export function parseChanPreferences(raw: string | null | undefined): ChanIndicatorPreferences {
  if (!raw) return { ...DEFAULT_CHAN_PREFERENCES, maPeriods: [...DEFAULT_CHAN_PREFERENCES.maPeriods], subs: [...DEFAULT_CHAN_PREFERENCES.subs] }
  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return { ...DEFAULT_CHAN_PREFERENCES, maPeriods: [...DEFAULT_CHAN_PREFERENCES.maPeriods], subs: [...DEFAULT_CHAN_PREFERENCES.subs] }
  }
  if (!parsed || typeof parsed !== 'object') {
    return { ...DEFAULT_CHAN_PREFERENCES, maPeriods: [...DEFAULT_CHAN_PREFERENCES.maPeriods], subs: [...DEFAULT_CHAN_PREFERENCES.subs] }
  }
  const value = parsed as Record<string, unknown>
  if (value.version !== CHAN_PREFERENCES_VERSION) {
    return { ...DEFAULT_CHAN_PREFERENCES, maPeriods: [...DEFAULT_CHAN_PREFERENCES.maPeriods], subs: [...DEFAULT_CHAN_PREFERENCES.subs] }
  }
  const periods = Array.isArray(value.maPeriods)
    ? [...new Set(value.maPeriods.filter((p): p is number => typeof p === 'number' && MA_SET.has(p)))].sort((a, b) => a - b)
    : [...DEFAULT_CHAN_PREFERENCES.maPeriods]
  const subs = Array.isArray(value.subs)
    ? (value.subs.filter((s): s is ChanSubKey => typeof s === 'string' && SUB_SET.has(s as ChanSubKey)))
    : [...DEFAULT_CHAN_PREFERENCES.subs]
  return {
    version: CHAN_PREFERENCES_VERSION,
    maPeriods: periods,
    bi: bool(value.bi, DEFAULT_CHAN_PREFERENCES.bi),
    xd: bool(value.xd, DEFAULT_CHAN_PREFERENCES.xd),
    zs: bool(value.zs, DEFAULT_CHAN_PREFERENCES.zs),
    signals: bool(value.signals, DEFAULT_CHAN_PREFERENCES.signals),
    fx: bool(value.fx, DEFAULT_CHAN_PREFERENCES.fx),
    overlayW: bool(value.overlayW, DEFAULT_CHAN_PREFERENCES.overlayW),
    overlayM: bool(value.overlayM, DEFAULT_CHAN_PREFERENCES.overlayM),
    subs: subs.length ? subs : [],
  }
}

export function serializeChanPreferences(prefs: ChanIndicatorPreferences): string {
  return JSON.stringify({ ...prefs, version: CHAN_PREFERENCES_VERSION })
}

/** 均线预设是否与当前周期集合一致。 */
export function presetActive(periods: number[], preset: MaPreset): boolean {
  return periods.length === preset.periods.length
    && [...periods].sort((a, b) => a - b).join(',') === [...preset.periods].sort((a, b) => a - b).join(',')
}

/** 当前 bar 数是否够算该周期（不够则不画，且界面上标灰）。 */
export function periodAvailable(period: number, barCount: number): boolean {
  return barCount >= period
}

/** 已开启项数量（用于工具箱角标）。 */
export function activeCount(prefs: ChanIndicatorPreferences): number {
  const flags = [prefs.bi, prefs.xd, prefs.zs, prefs.signals, prefs.fx, prefs.overlayW, prefs.overlayM]
  return flags.filter(Boolean).length + prefs.maPeriods.length + prefs.subs.length
}
