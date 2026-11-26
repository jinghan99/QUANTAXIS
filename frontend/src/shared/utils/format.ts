/** Deterministic number/date formatting used by every table and card. */

export function toNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

export function formatNumber(value: unknown, digits = 2): string {
  const parsed = toNumber(value)
  if (parsed === null) return '—'
  return parsed.toLocaleString('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

export function formatPrice(value: unknown, digits = 2): string {
  return formatNumber(value, digits)
}

/** Chinese market units: 亿 / 万 for large amounts. */
export function formatCompact(value: unknown, digits = 2): string {
  const parsed = toNumber(value)
  if (parsed === null) return '—'
  const abs = Math.abs(parsed)
  if (abs >= 1e8) return `${formatNumber(parsed / 1e8, digits)} 亿`
  if (abs >= 1e4) return `${formatNumber(parsed / 1e4, digits)} 万`
  return formatNumber(parsed, digits)
}

export function formatPercent(value: unknown, digits = 2): string {
  const parsed = toNumber(value)
  if (parsed === null) return '—'
  const sign = parsed > 0 ? '+' : ''
  return `${sign}${formatNumber(parsed * 100, digits)}%`
}

/** 无符号百分比：用于完整度、胜率、概率等 0..1 的比率。 */
export function formatRatioPercent(value: unknown, digits = 2): string {
  const parsed = toNumber(value)
  if (parsed === null) return '—'
  return `${formatNumber(parsed * 100, digits)}%`
}

export function formatSigned(value: unknown, digits = 2): string {
  const parsed = toNumber(value)
  if (parsed === null) return '—'
  const sign = parsed > 0 ? '+' : ''
  return `${sign}${formatNumber(parsed, digits)}`
}

export function changeClass(value: unknown): 'up' | 'down' | 'flat' {
  const parsed = toNumber(value)
  if (parsed === null || parsed === 0) return 'flat'
  return parsed > 0 ? 'up' : 'down'
}

/** Accepts ISO datetimes and returns YYYY-MM-DD. */
export function formatDate(value: unknown): string {
  if (typeof value !== 'string' || !value) return '—'
  const match = value.match(/^\d{4}-\d{2}-\d{2}/)
  if (match) return match[0]
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? '—' : parsed.toISOString().slice(0, 10)
}

export function formatDateTime(value: unknown): string {
  if (typeof value !== 'string' || !value) return '—'
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  const pad = (input: number) => String(input).padStart(2, '0')
  return `${parsed.getFullYear()}-${pad(parsed.getMonth() + 1)}-${pad(parsed.getDate())} ` +
    `${pad(parsed.getHours())}:${pad(parsed.getMinutes())}`
}

export function formatDuration(from: unknown, to: unknown): string {
  if (typeof from !== 'string' || typeof to !== 'string') return '—'
  const start = new Date(from).getTime()
  const end = new Date(to).getTime()
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return '—'
  const seconds = Math.round((end - start) / 1000)
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ${seconds % 60}s`
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`
}

export function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.min(100, Math.max(0, value))
}
