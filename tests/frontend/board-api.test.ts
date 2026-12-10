import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  getBoardFlowHistory, getBoardMembers, getBoards, getSecurityBoards,
} from '../../frontend/src/api/market'

afterEach(() => vi.unstubAllGlobals())

function json(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

describe('board api', () => {
  it('sends board filters and pagination to the desk endpoint', async () => {
    const fetchSpy = vi.fn(async () => json({ as_of_date: '2026-12-08', items: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getBoards({
      boardType: 'concept', asOfDate: '2026-12-08', query: '电池',
      sort: 'net_inflow', order: 'asc', limit: 20, offset: 40,
      hasFlow: true, hasMembers: true,
    })

    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/boards?')
    expect(url).toContain('board_type=concept')
    expect(url).toContain('as_of_date=2026-12-08')
    expect(url).toContain('query=%E7%94%B5%E6%B1%A0')
    expect(url).toContain('sort=net_inflow')
    expect(url).toContain('order=asc')
    expect(url).toContain('limit=20')
    expect(url).toContain('offset=40')
    expect(url).toContain('has_flow=1')
    expect(url).toContain('has_members=1')
  })

  it('omits empty filters and the as-of date when following the latest snapshot', async () => {
    const fetchSpy = vi.fn(async () => json({ items: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getBoards({ boardType: 'all' })

    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).not.toContain('as_of_date=')
    expect(url).not.toContain('has_flow=')
    expect(url).not.toContain('has_members=')
    expect(url).toContain('board_type=all')
  })

  it('sends board code, member sort and pagination', async () => {
    const fetchSpy = vi.fn(async () => json({ items: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getBoardMembers({
      boardCode: 'hangye_ZG87', asOfDate: '2026-12-08', query: '600',
      limit: 10, offset: 20, sort: 'change_pct', order: 'desc',
    })

    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/board-members?')
    expect(url).toContain('board_code=hangye_ZG87')
    expect(url).not.toContain('board_id=')
    expect(url).toContain('as_of_date=2026-12-08')
    expect(url).toContain('sort=change_pct')
    expect(url).toContain('order=desc')
    expect(url).toContain('limit=10')
    expect(url).toContain('offset=20')
  })

  it('encodes the board identity for the member endpoint', async () => {
    const fetchSpy = vi.fn(async () => json({ items: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getBoardMembers({ boardId: 'sina:hangye_ZG87', limit: 10 })

    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/board-members?')
    expect(url).toContain('board_id=sina%3Ahangye_ZG87')
    expect(url).toContain('limit=10')
  })

  it('requests board flow history by code and range', async () => {
    const fetchSpy = vi.fn(async () => json({ status: 'available', points: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getBoardFlowHistory({ boardCode: 'hangye_ZG87', days: 60 })

    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/board-flow-history?')
    expect(url).toContain('board_code=hangye_ZG87')
    expect(url).toContain('days=60')
  })

  it('requests security boards with the security identity', async () => {
    const fetchSpy = vi.fn(async () => json({ industry: [], concept: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await getSecurityBoards({ security: 'SH:600000' })

    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/desk/security-boards?')
    expect(url).toContain('security=SH%3A600000')
    expect(url).not.toContain('as_of_date=')
  })
})
