import { afterEach, describe, expect, it, vi } from 'vitest'
import { getKline } from '../../frontend/src/api/market'

afterEach(() => vi.unstubAllGlobals())

function json(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

describe('kline freq contract', () => {
  it('passes freq to /desk/kline and keeps the daily default', async () => {
    const fetchSpy = vi.fn(async () => json({ security: 'SH:600000', bars: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getKline('SH:600000', '2026-12-01', '2026-12-08', 'raw')
    expect(String(fetchSpy.mock.calls[0][0])).toContain('freq=day')

    await getKline('SH:600000', '2026-12-01', '2026-12-08', 'raw', undefined, '60min')
    const url = String(fetchSpy.mock.calls[1][0])
    expect(url).toContain('freq=60min')
    expect(url).toContain('security=SH%3A600000')
  })
})
