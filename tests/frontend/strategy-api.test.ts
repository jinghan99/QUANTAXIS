import { afterEach, describe, expect, it, vi } from 'vitest'
import { createRun, getBacktestSummary, getCandidates, getPitAudit, getPreflight, getStockSnapshot, listModels, refreshBacktest, startTraining } from '../../frontend/src/api/strategies/funnel'
import { getChart, getChartAnalysis, getChartBars, getDefaults as getVpaDefaults, getHotSecurities, listLatestScans, listScanRuns, recordSecurityView, submitRun, triggerScan } from '../../frontend/src/api/strategies/vpa'

afterEach(() => vi.unstubAllGlobals())

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), { status, headers: { 'Content-Type': 'application/json' } })
}

describe('funnel api mapping', () => {
  it('posts the scan payload to the funnel service path', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ run_id: 'a'.repeat(32), status: 'queued' }, 202))
    vi.stubGlobal('fetch', fetchSpy)
    const result = await createRun({ as_of_date: '2026-11-03', target_date: '2026-11-04', budget_yuan: '100000' })
    expect(result.run_id).toBe('a'.repeat(32))
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/strategies/funnel/api/runs')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({
      as_of_date: '2026-11-03', target_date: '2026-11-04', budget_yuan: '100000',
    })
  })

  it('keeps candidate pagination and filters in the query string', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ total: 0, items: [] }))
    vi.stubGlobal('fetch', fetchSpy)
    await getCandidates('a'.repeat(32), { offset: 50, limit: 25, signal: 'buy', sort: 'score', q: '600' })
    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/strategies/funnel/api/runs/' + 'a'.repeat(32) + '/candidates')
    expect(url).toContain('offset=50')
    expect(url).toContain('limit=25')
    expect(url).toContain('signal=buy')
    expect(url).toContain('q=600')
  })

  it('surfaces preflight blocking reasons as business payloads', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({ ready: false, blocking_reasons: ['missing qfq'] })))
    const report = await getPreflight('2026-11-03')
    expect(report.ready).toBe(false)
    expect(report.blocking_reasons).toEqual(['missing qfq'])
  })

  it('reads a stock snapshot for a selected run', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ run: { run_id: 'r1' }, candidate: { security_id: 'SZ:300390' } }))
    vi.stubGlobal('fetch', fetchSpy)
    const result = await getStockSnapshot('SZ:300390', 'r1')
    expect(result.candidate.security_id).toBe('SZ:300390')
    expect(String(fetchSpy.mock.calls[0][0])).toContain('/strategies/funnel/api/stocks/SZ:300390/signals/r1')
  })

  it('reads a run backtest summary and refreshes it', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({
      run_id: 'a'.repeat(32), total_rows: 2, matured_rows: 1,
      pending: { pending: 1 }, groups: [{ signal: 'buy', horizon: 1, n: 1, wins: 1, win_rate: 1 }],
    }))
    vi.stubGlobal('fetch', fetchSpy)
    const summary = await getBacktestSummary({ run_id: 'a'.repeat(32) })
    expect(summary.groups[0].win_rate).toBe(1)
    expect(String(fetchSpy.mock.calls[0][0]))
      .toContain('/strategies/funnel/api/backtest/summary?run_id=' + 'a'.repeat(32))
    await refreshBacktest('a'.repeat(32))
    const [url, init] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(url).toContain('/strategies/funnel/api/backtest/refresh?run_id=' + 'a'.repeat(32))
    expect(init.method).toBe('POST')
  })

  it('reads the strict-PIT audit for a run', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({
      run_id: 'a'.repeat(32), as_of_date: '2026-11-06', data_mode: 'pit',
      status: 'ready', ready: true, components: [], blocking_reasons: [],
    }))
    vi.stubGlobal('fetch', fetchSpy)
    const audit = await getPitAudit('a'.repeat(32))
    expect(audit.ready).toBe(true)
    expect(String(fetchSpy.mock.calls[0][0]))
      .toContain('/strategies/funnel/api/runs/' + 'a'.repeat(32) + '/pit')
  })

  it('maps model registry active objects and starts a training task', async () => {
    const fetchSpy = vi.fn(async (input: string) => {
      if (String(input).endsWith('/models')) return jsonResponse({ items: [{ model_version: 'm1' }], active: { model_version: 'm1' }, runtime: {} })
      return jsonResponse({ training_run_id: 't1', pid: 1, log_path: '/tmp/t1.log' }, 202)
    })
    vi.stubGlobal('fetch', fetchSpy)
    const models = await listModels()
    expect(models.active?.model_version).toBe('m1')
    const task = await startTraining({ as_of: '2026-11-04', n_estimators: 10, activate: true })
    expect(task.training_run_id).toBe('t1')
    const [url, init] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(url).toBe('/strategies/funnel/api/models/train')
    expect(JSON.parse(String(init.body))).toMatchObject({ as_of: '2026-11-04', n_estimators: 10, activate: true })
  })
})

describe('vpa api mapping', () => {
  it('posts chart requests with the requested adjustment mode', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ security_id: 'SZ:000001', bars: [] }))
    vi.stubGlobal('fetch', fetchSpy)
    await getChart({ security_id: 'SZ:000001', start_date: '2026-01-01', end_date: '2026-11-04', mode: 'qfq', timeframe: '60min' })
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/vpa/api/chart')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toMatchObject({
      security_id: 'SZ:000001', start_date: '2026-01-01', end_date: '2026-11-04',
      mode: 'qfq', timeframe: '60min',
    })
  })

  it('splits bars and analysis requests without changing the full chart call', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ security_id: 'SZ:000001', bars: [] }))
    vi.stubGlobal('fetch', fetchSpy)
    const body = { security_id: 'SZ:000001', start_date: '2026-01-01', end_date: '2026-11-04',
                   mode: 'retrospective_reconstruction', timeframe: 'day' as const }
    await getChartBars(body)
    await getChartAnalysis(body)
    const [barUrl, barInit] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    const [analysisUrl, analysisInit] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(barUrl).toBe('/vpa/api/chart')
    expect(JSON.parse(String(barInit.body))).toMatchObject({ ...body, include_analysis: false })
    expect(analysisUrl).toBe('/vpa/api/analysis')
    expect(JSON.parse(String(analysisInit.body))).toEqual(body)
  })

  it('reads defaults and submits analyze runs to the vpa service', async () => {
    const fetchSpy = vi.fn(async (input: string) => {
      if (String(input).endsWith('/vpa/api/defaults')) return jsonResponse({ security_id: 'SZ:000001' })
      return jsonResponse({ run_id: 'r1', status: 'queued' }, 202)
    })
    vi.stubGlobal('fetch', fetchSpy)
    const defaults = await getVpaDefaults()
    expect(defaults.security_id).toBe('SZ:000001')
    const run = await submitRun({ security_id: 'SZ:000001', start_date: '2026-01-01', kind: 'analyze' })
    expect(run.run_id).toBe('r1')
    const [url, init] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(url).toBe('/vpa/api/runs')
    expect(JSON.parse(String(init.body))).toMatchObject({ kind: 'analyze' })
  })

  it('reads the hot list and records view receipts on the vpa service', async () => {
    const fetchSpy = vi.fn(async (input: string) => {
      if (String(input).includes('/vpa/api/hot')) {
        return jsonResponse({ status: 'available', items: [{ security_id: 'SH:601899', name: '紫金矿业' }], limit: 10, window_days: 90 })
      }
      return jsonResponse({ status: 'completed', security_id: 'SH:601899', view_count: 2 })
    })
    vi.stubGlobal('fetch', fetchSpy)
    const hot = await getHotSecurities(10, 30)
    expect(hot.items[0].name).toBe('紫金矿业')
    const hotUrl = String(fetchSpy.mock.calls[0][0])
    expect(hotUrl).toContain('/vpa/api/hot')
    expect(hotUrl).toContain('limit=10')
    expect(hotUrl).toContain('window_days=30')
    const receipt = await recordSecurityView('SH:601899')
    expect(receipt.view_count).toBe(2)
    const [url, init] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(url).toBe('/vpa/api/views')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ security_id: 'SH:601899' })
  })

  it('reads daily scan runs and queues a full scan', async () => {
    const fetchSpy = vi.fn(async (input: string) => {
      const url = String(input)
      if (url.includes('/vpa/api/scans/latest')) {
        return jsonResponse({ items: [{ security_id: 'SH:601899', name: '紫金矿业', as_of_date: '2026-11-06', status: 'completed' }] })
      }
      if (url.includes('/vpa/api/scans?')) {
        return jsonResponse({ items: [{ run_id: 'r1', status: 'completed', as_of_date: '2026-11-06', total: 2 }] })
      }
      return jsonResponse({ status: 'queued', run_id: 'scan1' }, 202)
    })
    vi.stubGlobal('fetch', fetchSpy)
    const runs = await listScanRuns(1, '60min')
    expect(runs[0].run_id).toBe('r1')
    expect(String(fetchSpy.mock.calls[0][0])).toContain('timeframe=60min')
    const latest = await listLatestScans(5, '2026-11-06', 'completed', 'attention', '60min')
    expect(latest[0].name).toBe('紫金矿业')
    const latestUrl = String(fetchSpy.mock.calls[1][0])
    expect(latestUrl).toContain('as_of=2026-11-06')
    expect(latestUrl).toContain('status=completed')
    expect(latestUrl).toContain('timeframe=60min')
    const queued = await triggerScan({ limit: 3, timeframe: '60min' })
    expect(queued.run_id).toBe('scan1')
    const [url, init] = fetchSpy.mock.calls[2] as unknown as [string, RequestInit]
    expect(url).toBe('/vpa/api/scans')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ limit: 3, timeframe: '60min' })
  })
})
