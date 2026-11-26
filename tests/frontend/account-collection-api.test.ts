import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  addFunds, closePosition, createDeskAccount, getDeskAccount, getPositionOperations,
  listDeskAccounts, openPosition,
} from '../../frontend/src/api/accounts'
import { createCollectionTask, repairCollectionTask, runFunnelJob } from '../../frontend/src/api/collection'
import { getUniverse } from '../../frontend/src/api/market'

afterEach(() => vi.unstubAllGlobals())

function json(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), { status, headers: { 'Content-Type': 'application/json' } })
}

describe('desk account api', () => {
  it('maps list/create/funds/positions to the desk endpoints', async () => {
    const fetchSpy = vi.fn(async () => json({ items: [] }))
    vi.stubGlobal('fetch', fetchSpy)

    await listDeskAccounts('backtest')
    expect(String(fetchSpy.mock.calls[0][0])).toBe('/desk/accounts?model=backtest')

    fetchSpy.mockResolvedValueOnce(json({ account_cookie: 'qa_demo' }))
    await createDeskAccount({ model: 'backtest', cookie: 'qa_demo', initial_cash: '100000' })
    let [url, init] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(url).toBe('/desk/accounts')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toMatchObject({ model: 'backtest', cookie: 'qa_demo' })

    fetchSpy.mockResolvedValueOnce(json({ account: {}, cash: 0, positions: [], operations: [] }))
    await getDeskAccount('qa_demo', 'realtime')
    expect(String(fetchSpy.mock.calls[2][0])).toBe('/desk/accounts/qa_demo?model=realtime')

    fetchSpy.mockResolvedValueOnce(json({ cash: 1 }))
    await addFunds('qa_demo', { model: 'backtest', amount: '1000', note: 'test' })
    ;[url, init] = fetchSpy.mock.calls[3] as unknown as [string, RequestInit]
    expect(url).toBe('/desk/accounts/qa_demo/funds')
    expect(JSON.parse(String(init.body))).toEqual({ model: 'backtest', amount: '1000', note: 'test' })

    fetchSpy.mockResolvedValueOnce(json({ position: {} }))
    await openPosition('qa_demo', {
      model: 'backtest', security_id: 'SH:600000', quantity: 100, price: '10.00',
    })
    ;[url, init] = fetchSpy.mock.calls[4] as unknown as [string, RequestInit]
    expect(url).toBe('/desk/accounts/qa_demo/positions')
    expect(JSON.parse(String(init.body))).toMatchObject({ security_id: 'SH:600000', quantity: 100 })

    fetchSpy.mockResolvedValueOnce(json({ security_id: 'SH:600000' }))
    await closePosition('qa_demo', 'backtest', 'SH:600000')
    ;[url, init] = fetchSpy.mock.calls[5] as unknown as [string, RequestInit]
    expect(init.method).toBe('DELETE')
    expect(url).toContain('/desk/accounts/qa_demo/positions/SH%3A600000')
    expect(url).toContain('model=backtest')

    fetchSpy.mockResolvedValueOnce(json({ items: [{ kind: 'position_open', model: 'realtime' }] }))
    const operations = await getPositionOperations('SH:600000', 'realtime')
    expect(operations).toHaveLength(1)
    expect(String(fetchSpy.mock.calls[6][0]))
      .toBe('/desk/positions/operations?security_id=SH%3A600000&model=realtime')
  })
})

describe('collection launcher api', () => {
  it('posts bounded collection requests and funnel jobs', async () => {
    const fetchSpy = vi.fn(async () => json({ task_id: 'a'.repeat(32), status: 'queued' }, 202))
    vi.stubGlobal('fetch', fetchSpy)

    await createCollectionTask({
      start_date: '2026-11-01', end_date: '2026-11-04', mode: 'incremental',
      period: '60min', source_mode: 'tdx_protocol', scope: 'specified',
      securities: ['SH:600000'],
    })
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/data/collection/tasks')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toMatchObject({
      start_date: '2026-11-01', end_date: '2026-11-04', mode: 'incremental',
      period: '60min', source_mode: 'tdx_protocol', scope: 'specified',
      securities: ['SH:600000'],
    })

    fetchSpy.mockResolvedValueOnce(json({ task_id: 'b'.repeat(32), status: 'queued', repair_of: 'a'.repeat(32) }, 202))
    await repairCollectionTask('a'.repeat(32))
    const [repairUrl, repairInit] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(repairUrl).toBe('/data/collection/tasks/' + 'a'.repeat(32) + '/repair')
    expect(repairInit.method).toBe('POST')

    fetchSpy.mockResolvedValueOnce(json({ status: 'completed' }))
    await runFunnelJob('board')
    const [jobUrl, jobInit] = fetchSpy.mock.calls[2] as unknown as [string, RequestInit]
    expect(jobUrl).toBe('/desk/funnel-jobs')
    expect(JSON.parse(String(jobInit.body))).toEqual({ kind: 'board' })

    fetchSpy.mockResolvedValueOnce(json({ securities: ['SH:600000'], count: 1 }))
    const universe = await getUniverse()
    expect(universe).toEqual(['SH:600000'])
    expect(String(fetchSpy.mock.calls[3][0])).toBe('/desk/universe')
  })
})
