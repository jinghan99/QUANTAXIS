import { beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ getKline: vi.fn() }))

vi.mock('../../frontend/src/api/market', () => ({ getKline: api.getKline }))

import { fallbackWarning, loadKlineWithFallback } from '../../frontend/src/shared/utils/klineFallback'
import { ApiError } from '../../frontend/src/shared/api/client'

const security = 'BJ:920298'
const start = '2026-08-07'
const end = '2026-11-05'
const signal = new AbortController().signal

function qfq(rows: number, coverage: 'partial' | 'full') {
  return {
    security, market: 'BJ', code: '920298', adjustment: 'qfq', snapshot_id: 'snap-1',
    anchor: end, snapshot_coverage: { start: '2026-11-05', end: '2026-11-05' },
    coverage, start, end, rows, first_date: '2026-11-05', last_date: '2026-11-05',
    truncated: false, limit: 2000, bars: [], units: {},
  }
}

function raw(rows: number) {
  return {
    security, market: 'BJ', code: '920298', adjustment: 'raw', snapshot_id: null,
    anchor: null, snapshot_coverage: null, coverage: 'raw', start, end, rows,
    first_date: '2026-09-16', last_date: '2026-11-05', truncated: false, limit: 2000,
    bars: [], units: {},
  }
}

describe('K-line QFQ fallback', () => {
  beforeEach(() => api.getKline.mockReset())

  it('falls back to RAW when the QFQ snapshot has almost no bars', async () => {
    api.getKline.mockResolvedValueOnce(qfq(1, 'partial')).mockResolvedValueOnce(raw(31))

    const result = await loadKlineWithFallback(security, start, end, 'qfq', signal)

    expect(api.getKline).toHaveBeenNthCalledWith(1, security, start, end, 'qfq', signal)
    expect(api.getKline).toHaveBeenNthCalledWith(2, security, start, end, 'raw', signal)
    expect(result.adjustment).toBe('raw')
    expect(result.display_fallback).toBe(true)
    expect(result.qfq_snapshot?.rows).toBe(1)
    expect(fallbackWarning(result)).toContain('前复权快照仅覆盖')
    expect(fallbackWarning(result)).toContain('不复权日线（31 根')
  })

  it('keeps a usable partial QFQ snapshot without a RAW request', async () => {
    api.getKline.mockResolvedValueOnce(qfq(80, 'partial'))

    const result = await loadKlineWithFallback(security, start, end, 'qfq', signal)

    expect(api.getKline).toHaveBeenCalledTimes(1)
    expect(result.display_fallback).toBeUndefined()
    expect(result.adjustment).toBe('qfq')
    expect(fallbackWarning(result)).toBe('')
  })

  it('does not fall back when the user explicitly requests RAW', async () => {
    api.getKline.mockResolvedValueOnce(raw(31))

    const result = await loadKlineWithFallback(security, start, end, 'raw', signal)

    expect(api.getKline).toHaveBeenCalledTimes(1)
    expect(result.adjustment).toBe('raw')
    expect(result.display_fallback).toBeUndefined()
  })

  it('falls back to RAW when QFQ is unavailable', async () => {
    api.getKline
      .mockRejectedValueOnce(new ApiError('没有前复权快照', 503))
      .mockResolvedValueOnce(raw(31))

    const result = await loadKlineWithFallback(security, start, end, 'qfq', signal)

    expect(result.display_fallback).toBe(true)
    expect(result.adjustment).toBe('raw')
    expect(fallbackWarning(result)).toContain('当前显示不复权日线')
    expect(fallbackWarning(result)).toContain('服务暂不可用')
  })

  it('keeps the sparse QFQ response when RAW also fails', async () => {
    api.getKline
      .mockResolvedValueOnce(qfq(1, 'partial'))
      .mockRejectedValueOnce(new ApiError('RAW 不可用', 503))

    const result = await loadKlineWithFallback(security, start, end, 'qfq', signal)

    expect(result.adjustment).toBe('qfq')
    expect(result.display_fallback).toBeUndefined()
    expect(fallbackWarning(result)).toContain('且不复权日线加载失败')
  })
})
