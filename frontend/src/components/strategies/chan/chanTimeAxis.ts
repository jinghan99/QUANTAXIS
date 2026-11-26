/** 时间轴中文化与按级别粒度显示（纯函数，便于单测）。 */
import type { ChanFreq } from '../../../api/strategies/chan'

export type AxisMode = 'date' | 'datetime' | 'month'

/** 与 lightweight-charts 的 TickMarkType 数值一致（避免测试依赖该库）。 */
export const TICK_YEAR = 0
export const TICK_MONTH = 1
export const TICK_DAY = 2
export const TICK_TIME = 3
export const TICK_TIME_SECONDS = 4

/**
 * 级别 → 时间轴粒度。
 *
 * - 日线/周线：以「日」为单位，刻度显示 `日`、`月`、`年`；
 * - 60 分钟：以「时:分」为单位，开启 timeVisible；
 * - 月线：以「月」为单位。
 */
export function axisModeOf(freq: ChanFreq): AxisMode {
  if (freq === '60m') return 'datetime'
  if (freq === 'M') return 'month'
  return 'date'
}

interface DateParts {
  year: number
  month: number
  day: number
  hour: number
  minute: number
  second: number
}

function partsOf(time: unknown): DateParts | null {
  if (typeof time === 'number' && Number.isFinite(time)) {
    const d = new Date(time * 1000)
    return {
      year: d.getFullYear(), month: d.getMonth() + 1, day: d.getDate(),
      hour: d.getHours(), minute: d.getMinutes(), second: d.getSeconds(),
    }
  }
  if (typeof time === 'string') {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(time)
    if (!m) return null
    const rest = /(\d{2}):(\d{2})(?::(\d{2}))?/.exec(time)
    return {
      year: Number(m[1]), month: Number(m[2]), day: Number(m[3]),
      hour: rest ? Number(rest[1]) : 0,
      minute: rest ? Number(rest[2]) : 0,
      second: rest && rest[3] ? Number(rest[3]) : 0,
    }
  }
  if (time && typeof time === 'object') {
    const bd = time as { year?: number; month?: number; day?: number }
    if (bd.year && bd.month && bd.day) {
      return { year: bd.year, month: bd.month, day: bd.day, hour: 0, minute: 0, second: 0 }
    }
  }
  return null
}

const pad = (n: number): string => String(n).padStart(2, '0')

/** 轴刻度文案：按 tick 粒度给中文短标签。 */
export function formatTick(time: unknown, tickType: number, mode: AxisMode): string {
  const p = partsOf(time)
  if (!p) return ''
  switch (tickType) {
    case TICK_YEAR:
      return `${p.year}年`
    case TICK_MONTH:
      return `${p.month}月`
    case TICK_DAY:
      if (mode === 'datetime') return `${p.month}月${p.day}日`
      if (mode === 'month') return `${p.month}月`
      // 日线在缩放较小时也会出现日刻度，必须带月份，否则只剩 "5日" 无法定位
      return `${p.month}月${p.day}日`
    case TICK_TIME:
      return `${pad(p.hour)}:${pad(p.minute)}`
    case TICK_TIME_SECONDS:
      return `${pad(p.hour)}:${pad(p.minute)}:${pad(p.second)}`
    default:
      return mode === 'datetime'
        ? `${p.month}月${p.day}日 ${pad(p.hour)}:${pad(p.minute)}`
        : `${p.month}月${p.day}日`
  }
}

/** 十字光标/悬浮提示文案：给完整中文日期（分钟级带时分）。 */
export function formatCrosshair(time: unknown, mode: AxisMode): string {
  const p = partsOf(time)
  if (!p) return ''
  if (mode === 'month') return `${p.year}年${p.month}月`
  if (mode === 'datetime') {
    return `${p.year}年${p.month}月${p.day}日 ${pad(p.hour)}:${pad(p.minute)}`
  }
  return `${p.year}年${p.month}月${p.day}日`
}
