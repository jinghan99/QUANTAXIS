import { afterEach, describe, expect, it, vi } from 'vitest'
import { getQuotes } from '../../frontend/src/api/market'

afterEach(() => vi.unstubAllGlobals())

function json(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  })
}

describe('realtime quote api', () => {
  it('passes securities and indices to /desk/quote', async () => {
    const fetchSpy = vi.fn(async () => json({ status: 'available', items: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getQuotes({ securities: ['SH:600000'], indices: ['sh', 'cyb'] })
    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/quote?')
    expect(url).toContain('securities=SH%3A600000')
    expect(url).toContain('indices=sh%2Ccyb')
  })
})
