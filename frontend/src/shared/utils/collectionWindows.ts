/** 采集任务窗口切分与请求组装（纯函数，便于测试）。 */

export interface CollectionWindow {
  start: string
  end: string
}

export interface BackfillRequest {
  start_date: string
  end_date: string
  mode: 'incremental'
  period: 'day' | '60min'
  scope: 'specified'
  securities: string[]
  source_mode: 'tdx_protocol'
}

function toIso(value: Date): string {
  const year = value.getFullYear()
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function parseIso(value: string): Date {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new Error(`日期需为 YYYY-MM-DD：${value}`)
  }
  const parsed = new Date(`${value}T00:00:00`)
  if (Number.isNaN(parsed.getTime())) throw new Error(`非法日期：${value}`)
  return parsed
}

/**
 * 按采集接口限制（窗口 ≤ 3660 天）切分日期区间，返回**连续、无重叠**的窗口。
 */
export function splitWindows(start: string, end: string, maxDays = 3600): CollectionWindow[] {
  if (maxDays < 1) throw new Error('maxDays 必须 >= 1')
  const startDate = parseIso(start)
  const endDate = parseIso(end)
  if (startDate > endDate) throw new Error('start 不能晚于 end')
  const out: CollectionWindow[] = []
  let cursor = startDate
  while (cursor <= endDate) {
    const chunkEnd = new Date(cursor)
    chunkEnd.setDate(chunkEnd.getDate() + maxDays)
    const last = chunkEnd > endDate ? endDate : chunkEnd
    out.push({ start: toIso(cursor), end: toIso(last) })
    cursor = new Date(last)
    cursor.setDate(cursor.getDate() + 1)
  }
  return out
}

/** 单标的补齐请求：每个窗口一个 `incremental` 任务。 */
export function buildBackfillRequests(
  security: string,
  period: 'day' | '60min',
  windows: CollectionWindow[],
): BackfillRequest[] {
  if (!/^(SH|SZ|BJ)\d{6}$/.test(security)) {
    throw new Error(`证券代码需形如 SH600000：${security}`)
  }
  const identity = `${security.slice(0, 2)}:${security.slice(2)}`
  return windows.map(window => ({
    start_date: window.start,
    end_date: window.end,
    mode: 'incremental',
    period,
    scope: 'specified',
    securities: [identity],
    source_mode: 'tdx_protocol',
  }))
}
