import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

const api = vi.hoisted(() => ({
  getDefaults: vi.fn(),
  getChartBars: vi.fn(),
  getChartAnalysis: vi.fn(),
  getHotSecurities: vi.fn(),
  getRun: vi.fn(),
  getRunRows: vi.fn(),
  listLatestScans: vi.fn(),
  listRuns: vi.fn(),
  listScanRuns: vi.fn(),
  recordSecurityView: vi.fn(),
  searchSecurities: vi.fn(),
  submitRun: vi.fn(),
  triggerScan: vi.fn(),
}))

const routeQuery = vi.hoisted(() => ({ value: {} as Record<string, string> }))

vi.mock('../../frontend/src/api/strategies/vpa', () => api)
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: routeQuery.value }),
  useRouter: () => ({ push: vi.fn() }),
}))

import VpaView from '../../frontend/src/views/strategies/vpa/VpaView.vue'

const KlineStub = {
  name: 'KlineChart',
  props: ['bars', 'timeMode', 'volumeUnit', 'markers', 'viewportKey'],
  template: '<div class="kline-stub" :data-mode="timeMode" :data-volume="volumeUnit" />',
}
const ScanStub = {
  name: 'DailyScanCard',
  props: ['timeframe', 'run', 'scans'],
  emits: ['timeframe-change', 'select', 'trigger'],
  template: '<button class="scan-hourly" @click="$emit(\'timeframe-change\', \'60min\')">60m</button>',
}
const stubs = {
  KlineChart: KlineStub,
  DailyScanCard: ScanStub,
  HotSecuritiesCard: { template: '<div />' },
  BacktestForm: { template: '<div />' },
  RunResult: { template: '<div />' },
  SecurityTag: { template: '<span />' },
  PanelCard: { template: '<div><slot /><slot name="extra" /></div>' },
  StatCard: {
    props: ['label', 'value', 'hint'],
    template: '<div class="stat">{{ label }} {{ value }} {{ hint }}</div>',
  },
  StatusTag: { template: '<span />' },
}

function chartPayload(body: Record<string, unknown>) {
  const hourly = body.timeframe === '60min'
  return {
    status: 'partial',
    security_id: body.security_id,
    security_name: '浦发银行',
    security_source: 'TDX',
    timeframe: hourly ? '60min' : 'day',
    snapshot_id: hourly ? 'intraday-60min-test' : 'dev-qfq-canonical',
    snapshot_kind: hourly ? 'intraday' : 'canonical',
    price_basis: hourly ? 'daily_qfq_factor_applied' : 'qfq_at_cursor_or_end_anchor',
    available_at: '2026-11-07T00:00:00+00:00',
    latest_raw: hourly
      ? { date: '2026-11-06 15:00', close: 10.03, previous_close: 10.04, change_pct: -0.001 }
      : { date: '2026-11-06', close: 10.03, previous_close: 9.87, change_pct: 0.016 },
    snapshot_coverage: { start: '2026-09-01', end: '2026-11-06' },
    requested_start: body.start_date,
    requested_end: body.end_date,
    effective_start: hourly ? '2026-09-07' : '2020-01-02',
    effective_end: '2026-11-06',
    coverage: 'full',
    bars: [{
      date: hourly ? '2026-11-06T15:00:00+08:00' : '2026-11-06',
      open: 10.04, high: 10.07, low: 10.02, close: 10.03, volume: hourly ? 16202900 : 642707, amount: 162766448,
    }],
    analysis: {
      status: 'partial',
      events: [{
        event_id: hourly ? 'SH:600000:2026-11-06T15:00:00+08:00:shooting_star' : 'SH:600000:2026-11-06:shooting_star',
        kind: 'shooting_star', direction: 'bearish', status: 'observed',
        observed_on: hourly ? '2026-11-06T15:00:00+08:00' : '2026-11-06',
        confirmed_on: null,
      }],
      outlook: {
        bias: 'undetermined', evidence_strength: 'limited', stage_hypothesis: 'undetermined',
        validation_status: hourly ? 'intraday_not_calibrated' : 'not_market_validated',
        probability: null, horizon_forecasts: {}, alerts: { items: [], summary: {} },
      },
      features: {},
    },
  }
}

describe('VPA level switching', () => {
  beforeEach(() => {
    routeQuery.value = {}
    localStorage.clear()
    api.getDefaults.mockResolvedValue({
      security_id: 'SH:600000', start_date: '2026-09-01', end_date: '2026-11-06',
      parameters: { version: 'vpa_v2' }, policy: {},
    })
    api.getChartBars.mockImplementation(async (body: Record<string, unknown>) => chartPayload(body))
    api.getChartAnalysis.mockImplementation(async (body: Record<string, unknown>) => ({
      status: 'partial', analysis: chartPayload(body).analysis,
      analysis_status: 'ready', cached: false,
    }))
    api.getHotSecurities.mockResolvedValue({ items: [] })
    api.listRuns.mockResolvedValue([])
    api.listScanRuns.mockResolvedValue([])
    api.listLatestScans.mockResolvedValue([])
    api.recordSecurityView.mockResolvedValue({ status: 'completed', security_id: 'SH:600000', view_count: 1 })
    api.submitRun.mockResolvedValue({ run_id: 'run-1', status: 'queued', timeframe: '60min' })
    api.getRun.mockResolvedValue({ run_id: 'run-1', status: 'completed', timeframe: '60min' })
    api.getRunRows.mockResolvedValue([])
    api.searchSecurities.mockResolvedValue([])
    api.triggerScan.mockResolvedValue({ status: 'queued', run_id: 'scan-1' })
  })

  afterEach(() => vi.clearAllMocks())

  it('requests 60min, passes datetime mode, switches scan level and submits current stock', async () => {
    const wrapper = mount(VpaView, {
      global: { plugins: [ElementPlus], stubs },
    })
    await flushPromises()
    expect(api.getChartBars).toHaveBeenCalled()
    expect(api.getChartBars.mock.calls[0][0]).toMatchObject({ security_id: 'SH:600000', timeframe: 'day' })
    expect(api.getChartAnalysis).toHaveBeenCalled()
    expect(wrapper.findComponent(KlineStub).props('timeMode')).toBe('date')
    expect(String(wrapper.findComponent(KlineStub).props('bars')[0].date)).toBe('2026-11-06')
    expect(wrapper.text()).toContain('2026-11-06')

    const hourlyRadio = wrapper.findAll('input[type="radio"]')
      .find(input => (input.element as HTMLInputElement).value === '60min')
    expect(hourlyRadio).toBeTruthy()
    await hourlyRadio!.setValue(true)
    await flushPromises()

    const lastChart = api.getChartBars.mock.calls.at(-1)?.[0] as Record<string, unknown>
    expect(lastChart.timeframe).toBe('60min')
    expect(String(lastChart.start_date)).toBe('2026-09-07')
    expect(wrapper.findComponent(KlineStub).props('timeMode')).toBe('datetime')
    expect(wrapper.findComponent(KlineStub).props('volumeUnit')).toBe('股')
    expect(wrapper.findComponent(KlineStub).props('bars')[0].date).toContain('T15:00:00')
    expect(wrapper.text()).toContain('2026-11-06 15:00')

    await wrapper.get('.scan-hourly').trigger('click')
    await flushPromises()
    expect(wrapper.findComponent(ScanStub).props('timeframe')).toBe('60min')
    expect(api.listScanRuns.mock.calls.at(-1)?.[1]).toBe('60min')
    expect(api.listLatestScans.mock.calls.at(-1)?.[4]).toBe('60min')

    const analyze = wrapper.findAll('button').find(button => button.text().includes('分析当前60分钟'))
    expect(analyze).toBeTruthy()
    await analyze!.trigger('click')
    await flushPromises()
    expect(api.submitRun.mock.calls.at(-1)?.[0]).toMatchObject({
      security_id: 'SH:600000', timeframe: '60min', kind: 'analyze',
    })
    wrapper.unmount()
  })

  it('renders bars before the deferred analysis resolves', async () => {
    let release: (value: unknown) => void = () => {}
    api.getChartAnalysis.mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    const wrapper = mount(VpaView, { global: { plugins: [ElementPlus], stubs } })
    await flushPromises()

    expect(wrapper.findComponent(KlineStub).exists()).toBe(true)
    expect(wrapper.text()).toContain('量价分析计算中')

    release({ status: 'partial', analysis: chartPayload({ timeframe: 'day' }).analysis,
              analysis_status: 'ready', cached: false })
    await flushPromises()
    expect(wrapper.text()).not.toContain('量价分析计算中')
    expect(wrapper.text()).toContain('射击十字星')
    wrapper.unmount()
  })

  it('drops an older analysis response after switching timeframe', async () => {
    const pending: Array<(value: unknown) => void> = []
    api.getChartAnalysis.mockImplementation(() => new Promise(resolve => { pending.push(resolve) }))
    const wrapper = mount(VpaView, { global: { plugins: [ElementPlus], stubs } })
    await flushPromises()

    const hourlyRadio = wrapper.findAll('input[type="radio"]')
      .find(input => (input.element as HTMLInputElement).value === '60min')
    await hourlyRadio!.setValue(true)
    await flushPromises()
    expect(pending.length).toBe(2)

    const stale = chartPayload({ timeframe: 'day' }).analysis
    stale.events = [{ event_id: 'stale', kind: 'stale-event', direction: 'bearish',
                      status: 'observed', observed_on: '2026-11-06' }]
    pending[0]({ status: 'partial', analysis: stale, analysis_status: 'ready', cached: false })
    await flushPromises()
    expect(wrapper.text()).not.toContain('stale-event')

    const fresh = chartPayload({ timeframe: '60min' }).analysis
    fresh.events = [{ event_id: 'fresh', kind: 'fresh-event', direction: 'bullish',
                      status: 'observed', observed_on: '2026-11-06T15:00:00+08:00' }]
    pending[1]({ status: 'partial', analysis: fresh, analysis_status: 'ready', cached: false })
    await flushPromises()
    expect(wrapper.text()).toContain('fresh-event')
    wrapper.unmount()
  })

  it('restores the last loaded security when no query parameter is present', async () => {
    localStorage.setItem('quantaxis.vpa.lastSecurity', 'SZ:000001')
    const wrapper = mount(VpaView, { global: { plugins: [ElementPlus], stubs } })
    await flushPromises()
    expect(api.getChartBars.mock.calls[0][0]).toMatchObject({ security_id: 'SZ:000001' })
    wrapper.unmount()
  })

  it('lets an explicit query parameter override the remembered security', async () => {
    routeQuery.value = { security: 'SH:600000' }
    localStorage.setItem('quantaxis.vpa.lastSecurity', 'SZ:000001')
    const wrapper = mount(VpaView, { global: { plugins: [ElementPlus], stubs } })
    await flushPromises()
    expect(api.getChartBars.mock.calls[0][0]).toMatchObject({ security_id: 'SH:600000' })
    wrapper.unmount()
  })

  it('remembers the security after its bars load successfully', async () => {
    const wrapper = mount(VpaView, { global: { plugins: [ElementPlus], stubs } })
    await flushPromises()
    expect(localStorage.getItem('quantaxis.vpa.lastSecurity')).toBe('SH:600000')
    wrapper.unmount()
  })

  it('lists alerts in reverse chronological order', async () => {
    const alert = (id: string, observed: string) => ({
      alert_id: id, event_id: id, kind: 'shooting_star', severity: 'warning',
      direction: 'bearish', status: 'observed', observed_on: observed, confirmed_on: null,
      message: `message-${id}`, action: 'observe', trigger: null, invalidation: null,
      relative_volume: null, reference: 'ch11', probability: null,
    })
    api.getChartAnalysis.mockImplementationOnce(async (body: Record<string, unknown>) => {
      const analysis = chartPayload(body).analysis
      analysis.outlook.alerts = {
        items: [alert('a1', '2026-11-01'), alert('a3', '2026-11-05'), alert('a2', '2026-11-03')],
        summary: {},
      } as never
      return { status: 'partial', analysis, analysis_status: 'ready', cached: false }
    })
    const wrapper = mount(VpaView, { global: { plugins: [ElementPlus], stubs } })
    await flushPromises()
    const rows = wrapper.findAll('.alert-row')
    expect(rows).toHaveLength(3)
    expect(rows[0].text()).toContain('2026-11-05')
    expect(rows[1].text()).toContain('2026-11-03')
    expect(rows[2].text()).toContain('2026-11-01')
    wrapper.unmount()
  })
})
