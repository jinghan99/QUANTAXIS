/**
 * 指标工具箱目录：分组、均线预设、颜色与本地偏好校验。
 *
 * 纯函数模块，不依赖 Vue 或图表实例，便于单元测试。所有周期均为固定预设，
 * 不提供任意周期输入，避免指标参数失控。
 *
 * v2 新增「缠论结构」分组：K 线详情/策略页把后端 `/chan/chart` 的结构数据
 * 传入共享 `KlineChart` 即可开启；未接入的页面不会显示该分组。
 */

export type SubIndicatorKey = 'VOL' | 'MACD' | 'RSI' | 'KDJ' | 'ATR'
export type IndicatorKey = 'BOLL' | SubIndicatorKey
export type ChanIndicatorKey = 'FX' | 'BI' | 'XD' | 'ZS' | 'SIGNALS'

export interface ChanIndicator {
  key: ChanIndicatorKey
  label: string
  code: string
  description: string
}

export interface ChanPreferences {
  fx: boolean
  bi: boolean
  xd: boolean
  zs: boolean
  signals: boolean
}

export interface MaPreset {
  id: string
  label: string
  hint: string
  periods: number[]
}

export interface SubIndicator {
  key: SubIndicatorKey
  label: string
  code: string
  description: string
}

export interface IndicatorPreferences {
  version: number
  maPeriods: number[]
  boll: boolean
  vol: boolean
  macd: boolean
  rsi: boolean
  kdj: boolean
  atr: boolean
  chan: ChanPreferences
}

export const PREFERENCES_VERSION = 2
export const MA_PERIOD_OPTIONS = [5, 10, 20, 60, 120, 250] as const
export const DEFAULT_MA_PERIODS = [5, 10, 20, 60]

/** 主图均线固定配色，跨页面保持一致。 */
export const MA_COLORS: Record<number, string> = {
  5: '#3b82f6',
  10: '#eab308',
  20: '#a855f7',
  60: '#f97316',
  120: '#14b8a6',
  250: '#f43f5e',
}

export const MA_PRESETS: MaPreset[] = [
  { id: 'short', label: '短线', hint: '5/10/20', periods: [5, 10, 20] },
  { id: 'medium', label: '中线', hint: '20/60', periods: [20, 60] },
  { id: 'long', label: '长线', hint: '60/120/250', periods: [60, 120, 250] },
  { id: 'all', label: '全部', hint: '5/10/20/60/120/250', periods: [5, 10, 20, 60, 120, 250] },
]

export const SUB_INDICATORS: SubIndicator[] = [
  { key: 'VOL', label: '成交量', code: 'VOL', description: '成交量柱 + VMA5/10' },
  { key: 'MACD', label: 'MACD', code: 'MACD(12,26,9)', description: 'DIF / DEA / 柱' },
  { key: 'RSI', label: 'RSI', code: 'RSI(14)', description: '30 / 70 参考线' },
  { key: 'KDJ', label: 'KDJ', code: 'KDJ(9,3,3)', description: 'K / D / J' },
  { key: 'ATR', label: 'ATR', code: 'ATR(14)', description: '真实波幅均值（价格单位）' },
]

/** 缠论结构分组：默认关闭，避免打开 K 线就叠一层结构。 */
export const CHAN_INDICATORS: ChanIndicator[] = [
  { key: 'FX', label: '分型', code: 'FX', description: '顶/底分型箭头' },
  { key: 'BI', label: '笔', code: 'BI', description: '相邻分型连线' },
  { key: 'XD', label: '线段', code: 'XD', description: '笔序列构成的线段' },
  { key: 'ZS', label: '中枢', code: 'ZS', description: '叠加框 + 中轴' },
  { key: 'SIGNALS', label: '买卖点', code: 'B1/B2/B3·S1/S2/S3', description: '结构买卖点标记' },
]

export const DEFAULT_CHAN_PREFERENCES: ChanPreferences = {
  fx: false,
  bi: false,
  xd: false,
  zs: false,
  signals: false,
}

export const CHAN_FIELDS: Record<ChanIndicatorKey, keyof ChanPreferences> = {
  FX: 'fx',
  BI: 'bi',
  XD: 'xd',
  ZS: 'zs',
  SIGNALS: 'signals',
}

const ALLOWED_PERIODS = new Set<number>(MA_PERIOD_OPTIONS)

export const SUB_FIELDS: Record<SubIndicatorKey, 'vol' | 'macd' | 'rsi' | 'kdj' | 'atr'> = {
  VOL: 'vol',
  MACD: 'macd',
  RSI: 'rsi',
  KDJ: 'kdj',
  ATR: 'atr',
}

export function defaultChanPreferences(): ChanPreferences {
  return { ...DEFAULT_CHAN_PREFERENCES }
}

export function defaultPreferences(maPeriods: number[] = DEFAULT_MA_PERIODS): IndicatorPreferences {
  return {
    version: PREFERENCES_VERSION,
    maPeriods: normalizeMaPeriods(maPeriods),
    boll: false,
    vol: true,
    macd: false,
    rsi: false,
    kdj: false,
    atr: false,
    chan: defaultChanPreferences(),
  }
}

/** 只保留预设周期，去重并升序；非法输入返回空数组（均线关闭）。 */
export function normalizeMaPeriods(values: unknown): number[] {
  if (!Array.isArray(values)) return []
  const seen = new Set<number>()
  for (const value of values) {
    const period = Number(value)
    if (Number.isInteger(period) && ALLOWED_PERIODS.has(period)) seen.add(period)
  }
  return [...seen].sort((left, right) => left - right)
}

export function samePeriods(left: number[], right: number[]): boolean {
  const a = normalizeMaPeriods(left)
  const b = normalizeMaPeriods(right)
  return a.length === b.length && a.every((value, index) => value === b[index])
}

export function missingMaPeriods(periods: number[], barCount: number): number[] {
  return normalizeMaPeriods(periods).filter(period => barCount < period)
}

/** 校验缠论结构偏好；缺省/非法字段回退默认（默认全关）。 */
export function normalizeChanPreferences(value: unknown): ChanPreferences {
  const fallback = defaultChanPreferences()
  if (!value || typeof value !== 'object') return fallback
  const raw = value as Record<string, unknown>
  return {
    fx: typeof raw.fx === 'boolean' ? raw.fx : fallback.fx,
    bi: typeof raw.bi === 'boolean' ? raw.bi : fallback.bi,
    xd: typeof raw.xd === 'boolean' ? raw.xd : fallback.xd,
    zs: typeof raw.zs === 'boolean' ? raw.zs : fallback.zs,
    signals: typeof raw.signals === 'boolean' ? raw.signals : fallback.signals,
  }
}

export function parsePreferences(raw: string | null, fallback: IndicatorPreferences = defaultPreferences()): IndicatorPreferences {
  if (!raw) return fallback
  try {
    const parsed = JSON.parse(raw) as Partial<IndicatorPreferences> | null
    // v1 没有 chan 字段：迁移时保留用户已有均线/副图选择，缠论结构默认关闭。
    if (!parsed || (parsed.version !== 1 && parsed.version !== PREFERENCES_VERSION)) return fallback
    const maPeriods = normalizeMaPeriods(parsed.maPeriods)
    return {
      version: PREFERENCES_VERSION,
      // 主图均线与 BOLL 二选一：同时存在时保留均线，关闭 BOLL。
      maPeriods,
      boll: maPeriods.length > 0 ? false : Boolean(parsed.boll),
      vol: typeof parsed.vol === 'boolean' ? parsed.vol : fallback.vol,
      macd: typeof parsed.macd === 'boolean' ? parsed.macd : fallback.macd,
      rsi: typeof parsed.rsi === 'boolean' ? parsed.rsi : fallback.rsi,
      kdj: typeof parsed.kdj === 'boolean' ? parsed.kdj : fallback.kdj,
      atr: typeof parsed.atr === 'boolean' ? parsed.atr : fallback.atr,
      chan: normalizeChanPreferences(parsed.chan),
    }
  } catch {
    return fallback
  }
}

export function serializePreferences(preferences: IndicatorPreferences): string {
  return JSON.stringify({
    version: PREFERENCES_VERSION,
    maPeriods: normalizeMaPeriods(preferences.maPeriods),
    boll: Boolean(preferences.boll),
    vol: Boolean(preferences.vol),
    macd: Boolean(preferences.macd),
    rsi: Boolean(preferences.rsi),
    kdj: Boolean(preferences.kdj),
    atr: Boolean(preferences.atr),
    chan: normalizeChanPreferences(preferences.chan),
  })
}
