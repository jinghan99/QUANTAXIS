/** Small pure metrics shared by the cockpit and account drawer. */

export interface EquityMetrics {
  points: number
  initial: number | null
  latest: number | null
  returnRatio: number | null
  maxDrawdown: number | null
  peak: number | null
  trough: number | null
}

export function equityMetrics(values: number[]): EquityMetrics {
  const clean = values.filter(value => Number.isFinite(value))
  if (!clean.length) {
    return { points: 0, initial: null, latest: null, returnRatio: null,
      maxDrawdown: null, peak: null, trough: null }
  }
  const initial = clean[0]
  const latest = clean[clean.length - 1]
  let peak = clean[0]
  let maxDrawdown = 0
  let peakValue = clean[0]
  let troughValue = clean[0]
  for (const value of clean) {
    if (value > peak) peak = value
    const drawdown = peak === 0 ? 0 : (value - peak) / peak
    if (drawdown < maxDrawdown) {
      maxDrawdown = drawdown
      peakValue = peak
      troughValue = value
    }
  }
  return {
    points: clean.length,
    initial,
    latest,
    returnRatio: initial === 0 ? null : latest / initial - 1,
    maxDrawdown,
    peak: peakValue,
    trough: troughValue,
  }
}

export function periodChange(bars: Array<{ open: number; close: number }>): number | null {
  if (!bars.length) return null
  const first = bars[0].open
  const last = bars[bars.length - 1].close
  if (!Number.isFinite(first) || !Number.isFinite(last) || first === 0) return null
  return last / first - 1
}

export function progressRatio(done: number, total: number): number {
  if (!Number.isFinite(done) || !Number.isFinite(total) || total <= 0) return 0
  return Math.min(1, Math.max(0, done / total))
}
