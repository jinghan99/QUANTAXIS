import { afterEach, describe, expect, it, vi } from 'vitest'
import { getTrendRanking } from '../../frontend/src/api/market'

afterEach(() => vi.unstubAllGlobals())

function json(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

describe('trend ranking api', () => {
  it('sends board profile, board, score and pagination params', async () => {
    const fetchSpy = vi.fn(async () => json({ as_of: '2026-11-25', ranking: { items: [] } }))
    vi.stubGlobal('fetch', fetchSpy)

    await getTrendRanking({
      board_kind: 'launch_20', board: 'cyb', limit: 20, offset: 40,
      min_score: 70, strong_only: true,
    })
    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/trend-ranking?')
    expect(url).toContain('board_kind=launch_20')
    expect(url).toContain('board=cyb')
    expect(url).toContain('limit=20')
    expect(url).toContain('offset=40')
    expect(url).toContain('min_score=70')
    expect(url).toContain('strong_only=true')
  })
})
