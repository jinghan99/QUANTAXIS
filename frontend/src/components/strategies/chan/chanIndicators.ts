/** 主图均线与副图指标（纯计算，输入为缠论 bar，输出与 bar 等长或短于 bar 的序列）。 */
import type { ChanBar } from '../../../api/strategies/chan'

export interface Point {
  index: number
  value: number
}

/** 简单移动平均：前 period-1 根无值（不补 0，避免画出虚假起点）。 */
export function movingAverage(bars: ChanBar[], period: number): Point[] {
  const out: Point[] = []
  if (period <= 0 || bars.length < period) return out
  let sum = 0
  for (let i = 0; i < bars.length; i += 1) {
    sum += bars[i].close
    if (i >= period) sum -= bars[i - period].close
    if (i >= period - 1) out.push({ index: i, value: sum / period })
  }
  return out
}

function ema(values: number[], period: number): number[] {
  if (!values.length) return []
  const k = 2 / (period + 1)
  const out = [values[0]]
  for (let i = 1; i < values.length; i += 1) out.push(values[i] * k + out[i - 1] * (1 - k))
  return out
}

export interface MacdSeries {
  dif: Point[]
  dea: Point[]
  hist: Point[]
}

/** MACD(12,26,9)：柱 = (DIF - DEA) × 2，与既有 KlineChart 口径一致。 */
export function macd(
  bars: ChanBar[], fast = 12, slow = 26, signal = 9,
): MacdSeries {
  if (bars.length < slow) return { dif: [], dea: [], hist: [] }
  const closes = bars.map(b => b.close)
  const fastEma = ema(closes, fast)
  const slowEma = ema(closes, slow)
  const dif = fastEma.map((v, i) => v - slowEma[i])
  const dea = ema(dif, signal)
  const hist = dif.map((v, i) => (v - dea[i]) * 2)
  return {
    dif: dif.map((value, index) => ({ index, value })),
    dea: dea.map((value, index) => ({ index, value })),
    hist: hist.map((value, index) => ({ index, value })),
  }
}

/** 成交量序列（原始 vol，不做单位换算）。 */
export function volumes(bars: ChanBar[]): Point[] {
  return bars.map((b, index) => ({ index, value: b.vol }))
}

/**
 * ATR（真实波幅均值），Wilder 平滑，默认 14。
 * 首个值取 period 个 TR 的简单均值，之后 ATR = (前值 × (period-1) + TR) / period。
 * 价格单位（元），不是百分比；不足 period+1 根时返回空数组。
 */
export function atr(bars: ChanBar[], period = 14): Point[] {
  if (period <= 0 || bars.length <= period) return []
  const trueRange = (index: number): number => {
    const bar = bars[index]
    const previous = bars[index - 1].close
    return Math.max(
      bar.high - bar.low,
      Math.abs(bar.high - previous),
      Math.abs(bar.low - previous),
    )
  }
  const output: Point[] = []
  let sum = 0
  for (let index = 1; index <= period; index += 1) sum += trueRange(index)
  let value = sum / period
  if (Number.isFinite(value)) output.push({ index: period, value })
  for (let index = period + 1; index < bars.length; index += 1) {
    value = (value * (period - 1) + trueRange(index)) / period
    if (Number.isFinite(value)) output.push({ index, value })
  }
  return output
}

/** 主图默认均线周期。 */
export const MA_PERIODS = [5, 10, 20, 60] as const
