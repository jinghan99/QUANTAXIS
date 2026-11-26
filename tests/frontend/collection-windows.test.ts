import { describe, expect, it } from 'vitest'
import {
  buildBackfillRequests,
  splitWindows,
} from '../../frontend/src/shared/utils/collectionWindows'

function daysBetween(a: string, b: string): number {
  const start = new Date(`${a}T00:00:00`).getTime()
  const end = new Date(`${b}T00:00:00`).getTime()
  return Math.round((end - start) / 86_400_000)
}

function plusOneDay(value: string): string {
  const date = new Date(`${value}T00:00:00`)
  date.setDate(date.getDate() + 1)
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

describe('splitWindows', () => {
  it('把 2015→2026 切成连续、不重叠且 ≤3600 天的窗口', () => {
    const windows = splitWindows('2015-01-01', '2026-11-16')
    expect(windows.length).toBeGreaterThan(1)
    expect(windows[0].start).toBe('2015-01-01')
    expect(windows[windows.length - 1].end).toBe('2026-11-16')
    for (let i = 0; i < windows.length; i++) {
      expect(daysBetween(windows[i].start, windows[i].end)).toBeLessThanOrEqual(3600)
      if (i > 0) expect(windows[i].start).toBe(plusOneDay(windows[i - 1].end))
    }
  })

  it('单日区间只产生一个窗口', () => {
    expect(splitWindows('2026-11-17', '2026-11-17')).toEqual([
      { start: '2026-11-17', end: '2026-11-17' },
    ])
  })

  it('start 晚于 end 时显式报错', () => {
    expect(() => splitWindows('2026-11-18', '2026-11-17')).toThrow()
  })

  it('非法日期格式报错', () => {
    expect(() => splitWindows('2015/01/01', '2026-11-16')).toThrow()
  })
})

describe('buildBackfillRequests', () => {
  it('生成单标的增量采集请求（带市场前缀）', () => {
    const windows = splitWindows('2015-01-01', '2026-11-16')
    const requests = buildBackfillRequests('SH601899', 'day', windows)
    expect(requests).toHaveLength(windows.length)
    for (const body of requests) {
      expect(body.mode).toBe('incremental')
      expect(body.period).toBe('day')
      expect(body.scope).toBe('specified')
      expect(body.securities).toEqual(['SH:601899'])
      expect(body.source_mode).toBe('tdx_protocol')
    }
  })

  it('60 分钟请求沿用同一窗口', () => {
    const windows = splitWindows('2024-01-01', '2026-11-16')
    const requests = buildBackfillRequests('SZ000001', '60min', windows)
    expect(requests.every(r => r.period === '60min')).toBe(true)
    expect(requests[0].securities).toEqual(['SZ:000001'])
  })

  it('拒绝裸代码', () => {
    expect(() => buildBackfillRequests('601899', 'day', splitWindows('2026-01-01', '2026-01-02'))).toThrow()
  })
})
