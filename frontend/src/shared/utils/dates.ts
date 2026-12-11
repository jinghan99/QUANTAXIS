/** Date helpers for K-line windows (local calendar, YYYY-MM-DD). */

export function todayIso(): string {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

/** Calendar date in Asia/Shanghai as YYYY-MM-DD. */
export function todayIsoShanghai(now = new Date()): string {
  const formatter = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  })
  const parts = Object.fromEntries(
    formatter.formatToParts(now).map(part => [part.type, part.value]),
  )
  return `${parts.year}-${parts.month}-${parts.day}`
}

/** Latest date whose A-share daily bar can be considered closed (Asia/Shanghai). */
export function latestPotentiallyClosedDateIso(now = new Date()): string {
  const formatter = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', hourCycle: 'h23',
  })
  const parts = Object.fromEntries(
    formatter.formatToParts(now).map(part => [part.type, part.value]),
  )
  let iso = `${parts.year}-${parts.month}-${parts.day}`
  if (Number(parts.hour) < 15) iso = shiftDays(iso, -1)
  while ([0, 6].includes(new Date(`${iso}T00:00:00`).getDay())) iso = shiftDays(iso, -1)
  return iso
}

export function shiftDays(isoDate: string, days: number): string {
  const parsed = new Date(`${isoDate}T00:00:00`)
  parsed.setDate(parsed.getDate() + days)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())}`
}

export type RangePreset = '1M' | '3M' | '6M' | '1Y' | 'YTD'

export const rangePresets: Array<{ id: RangePreset; label: string }> = [
  { id: '1M', label: '1 月' },
  { id: '3M', label: '3 月' },
  { id: '6M', label: '6 月' },
  { id: '1Y', label: '1 年' },
  { id: 'YTD', label: '年初至今' },
]

/** 行情详情默认区间：1 年（约 250 根日线），便于直接看中期趋势。 */
export const DEFAULT_RANGE_PRESET: RangePreset = '1Y'

export function rangeFor(preset: RangePreset, end = todayIso()): { start: string; end: string } {
  if (preset === 'YTD') return { start: `${end.slice(0, 4)}-01-01`, end }
  const days = preset === '1M' ? 30 : preset === '3M' ? 90 : preset === '6M' ? 180 : 365
  return { start: shiftDays(end, -days), end }
}

export function isValidIsoDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const parsed = new Date(`${value}T00:00:00`)
  return !Number.isNaN(parsed.getTime())
}
