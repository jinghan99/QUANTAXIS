/** Pure viewport/data helpers for the shared K-line chart. */

export interface LogicalRange {
  from: number
  to: number
}

export interface BarLike {
  date: string
  open: number
  high: number
  low: number
  close: number
  vol: number
  amount: number
}

export interface AutoViewportOptions {
  barCount: number
  width: number
  compact?: boolean
}

export interface AutoViewport {
  range: LogicalRange
  barSpacing: number
  rightOffset: number
  /** True when every bar in the current data set is inside the viewport. */
  showsAll: boolean
}

export type TimeLike = string | number | { year: number; month: number; day: number }

const DESKTOP_MIN_SPACING = 3.5
const DESKTOP_MAX_SPACING = 32
const COMPACT_MIN_SPACING = 3
const COMPACT_MAX_SPACING = 14
const DESKTOP_RIGHT_OFFSET = 3
const COMPACT_RIGHT_OFFSET = 1
const MS_PER_DAY = 24 * 60 * 60 * 1000

function finite(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

/**
 * Sort ascending, drop duplicate dates (last row wins) and reject rows that
 * cannot be drawn. Lightweight Charts requires strict ascending, unique times;
 * filtering here keeps one bad upstream row from breaking the whole series.
 */
export function normalizeBars<T extends BarLike>(bars: readonly T[]): T[] {
  const valid = bars
    .filter(bar => Boolean(bar?.date)
      && finite(bar.open) && finite(bar.high) && finite(bar.low) && finite(bar.close)
      && bar.high >= bar.low)
    .slice()
    .sort((left, right) => left.date.localeCompare(right.date))
  const byDate = new Map<string, T>()
  for (const bar of valid) byDate.set(bar.date, bar)
  return [...byDate.values()]
}

/**
 * Choose the initial/auto viewport from the available time-scale width.
 *
 * - Few bars: keep them readable (max spacing) and centre them.
 * - Normal windows: fit every loaded bar, with a small right margin.
 * - Long windows: show the latest readable slice instead of shrinking
 *   candles below `minSpacing`; the rest stays reachable by zooming/panning.
 */
export function computeAutoViewport(options: AutoViewportOptions): AutoViewport | null {
  const { width, compact = false } = options
  const barCount = Math.max(0, Math.floor(options.barCount))
  if (!finite(width) || width <= 0 || barCount <= 0) return null

  const minSpacing = compact ? COMPACT_MIN_SPACING : DESKTOP_MIN_SPACING
  const maxSpacing = compact ? COMPACT_MAX_SPACING : DESKTOP_MAX_SPACING
  const rightOffset = compact ? COMPACT_RIGHT_OFFSET : DESKTOP_RIGHT_OFFSET
  const minSpan = width / maxSpacing
  const maxSpan = width / minSpacing
  const baseSpacing = width / (barCount + rightOffset)
  const leftOffset = Math.min(compact ? 3 : 6, Math.max(1, Math.ceil((compact ? 26 : 36) / baseSpacing)))
  const desiredSpan = barCount + rightOffset + leftOffset

  if (desiredSpan < minSpan) {
    const padding = (minSpan - barCount) / 2
    return {
      range: { from: -padding, to: barCount + padding },
      barSpacing: maxSpacing,
      rightOffset,
      showsAll: true,
    }
  }

  if (desiredSpan > maxSpan) {
    return {
      range: { from: barCount + rightOffset - maxSpan, to: barCount + rightOffset },
      barSpacing: minSpacing,
      rightOffset,
      showsAll: false,
    }
  }

  return {
    range: { from: -leftOffset, to: barCount + rightOffset },
    barSpacing: width / desiredSpan,
    rightOffset,
    showsAll: true,
  }
}

/** Zoom around the centre of the current viewport (factor < 1 zooms in). */
export function zoomRange(range: LogicalRange, factor: number): LogicalRange {
  const center = (range.from + range.to) / 2
  const span = Math.max(1, (range.to - range.from) * factor)
  return { from: center - span / 2, to: center + span / 2 }
}

export function isoDateFromTime(time: TimeLike): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  if (typeof time === 'string') return time
  if (typeof time === 'number') {
    const day = new Date(time * 1000)
    return `${day.getUTCFullYear()}-${pad(day.getUTCMonth() + 1)}-${pad(day.getUTCDate())}`
  }
  if (time && typeof time === 'object' && 'year' in time) {
    return `${time.year}-${pad(time.month)}-${pad(time.day)}`
  }
  return String(time)
}

export function spanDays(firstDate: string | undefined, lastDate: string | undefined): number {
  if (!firstDate || !lastDate) return 0
  const parse = (value: string) => Date.parse(value.includes('T') ? value : `${value}T00:00:00Z`)
  const first = parse(firstDate)
  const last = parse(lastDate)
  if (!Number.isFinite(first) || !Number.isFinite(last) || last <= first) return 0
  return Math.round((last - first) / MS_PER_DAY)
}

/**
 * TradingView-style compact axis labels: month/day for up to a year, month
 * buckets for longer histories. Full dates stay in the crosshair/tooltip.
 */
export function tickLabel(time: TimeLike, days: number): string {
  const iso = isoDateFromTime(time)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso
  return days > 370 ? iso.slice(0, 7) : iso.slice(5)
}
