import { afterEach, describe, expect, it, vi } from 'vitest'
import { getMarketOverview } from '../../frontend/src/api/market'

afterEach(() => vi.unstubAllGlobals())

function json(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

describe('market overview api', () => {
  it('sends board, sort and pagination to the desk endpoint', async () => {
    const fetchSpy = vi.fn(async () => json({ as_of: '2026-11-04', stocks: { items: [] } }))
    vi.stubGlobal('fetch', fetchSpy)

    const payload = await getMarketOverview({
      board: 'cyb', sort: 'amount', order: 'asc', limit: 20, offset: 40,
    })
    expect(payload.as_of).toBe('2026-11-04')
    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/market-overview?')
    expect(url).toContain('board=cyb')
    expect(url).toContain('sort=amount')
    expect(url).toContain('order=asc')
    expect(url).toContain('limit=20')
    expect(url).toContain('offset=40')
  })
})
