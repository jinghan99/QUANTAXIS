import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import CockpitView from '../../frontend/src/views/cockpit/CockpitView.vue'
import { getCollectionTasks } from '../../frontend/src/api/collection'
import { getMarketOverview } from '../../frontend/src/api/market'
import { getSignalFeed } from '../../frontend/src/api/signals'
import type { MarketBreadth } from '../../frontend/src/api/market'

vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))

const marketFixture: MarketBreadth = {
  as_of: '2026-11-05',
  previous_date: '2026-11-04',
  latest_collected: { date: '2026-11-05', bars: 5578, ratio: 0.9602 },
  coverage: { stock_list: 5809, bars: 5578, ratio: 0.9602, status: 'complete' },
  fallback_reason: null,
  universe: {
    total: 5578, up: 4867, down: 627, flat: 84,
    limit_up: 93, limit_down: 1, with_previous: 5578, median_change_pct: 2.02,
  },
  distribution: [
    { key: 'limit_down', label: '跌停', count: 1 },
    { key: 'm2', label: '-2%', count: 104 },
    { key: 'zero', label: '0', count: 551 },
    { key: 'p2', label: '2%', count: 2050 },
    { key: 'limit_up', label: '涨停', count: 200 },
  ],
  yesterday_limit_up: { count: 127, sample: 127, average_change_pct: 4.27, up: 101, down: 22 },
  rating: {
    score: 9.7,
    advice: '大盘走势良好，积极参与',
    inputs: { up_ratio: 0.8725, median_change_pct: 2.02, limit_up: 93, limit_down: 1 },
  },
  indices: [
    { key: 'sh', label: '上证', symbol: '000001.SH', available: true, date: '2026-10-23',
      close: 3690.48, change: 32.4, change_pct: 0.89,
      bars: [{ date: '2026-10-22', close: 3658.1 }, { date: '2026-10-23', close: 3690.48 }] },
  ],
  stocks: { items: [], total: 5578, limit: 1, offset: 0, board: 'all', sort: 'change_pct', order: 'desc' },
  unavailable: [],
  methodology: [],
  units: {},
}

vi.mock('../../frontend/src/api/market', () => ({
  getOverview: vi.fn(async () => ({
    counts: { stock_list: 5809, stock_day: 8173200, stock_day_qfq: 8172400, market_data_tasks: 21 },
    counts_estimated: [],
    reference_dates: {
      SH: { security: 'SH:600000', date: '2026-11-05' },
      SZ: { security: 'SZ:000001', date: '2026-11-05' },
      BJ: { security: 'BJ:920000', date: '2026-11-05' },
    },
    reference_method: 'latest stock_day per market',
    units: {},
  })),
  getMarketOverview: vi.fn(async () => marketFixture),
}))

vi.mock('../../frontend/src/api/collection', () => ({
  getCollectionTasks: vi.fn(async () => []),
}))

vi.mock('../../frontend/src/api/system', () => ({
  getReadiness: vi.fn(async () => ({
    status: 'ready', environment: 'dev', mongodb_database: 'quantaxis',
  })),
  getSchedulerJobs: vi.fn(async () => []),
}))

vi.mock('../../frontend/src/api/accounts', () => ({
  listAccounts: vi.fn(async () => []),
}))

const signalFixture = {
  status: 'available',
  environment: 'dev',
  items: [{
    message_id: 'dev|chan|SH:600018|S2|2026-11-11',
    channel: 'chan' as const,
    channel_label: '缠论信号',
    signal_type: 'S2',
    signal_label: '二卖',
    severity: 'critical' as const,
    direction: 'bearish',
    scope: 'position' as const,
    scope_label: '持仓',
    security_id: 'SH:600018',
    name: '上港集团',
    as_of: '2026-11-13',
    observed_on: '2026-11-10',
    confirmed_on: '2026-11-11',
    signal_date: '2026-11-11',
    title: '缠论二卖 S2 已确认（持仓）',
    summary: '2026-11-11 日线已确认看空，收盘 5.73。',
    metrics: { close: 5.73, price_trigger: 5.85, price_invalidate: 5.85 },
    link: '/strategies/chan?security=SH:600018',
    source: {},
    rule_version: 'signal_delivery_v1',
    delivered_at: '2026-11-14T12:00:00+00:00',
    read_at: null,
  }],
  total: 1,
  unread: 1,
  total_all: 1,
  limit: 8,
  offset: 0,
  channel: 'all',
  scope: 'all',
  severity_min: 'info',
  unread_only: false,
  summary: { total: 1, unread: 1, by_channel: { chan: 1 }, by_scope: { position: 1 } },
  latest_delivery: {
    delivery_id: 'dev-manual-1',
    environment: 'dev',
    trigger: 'manual',
    status: 'partial',
    as_of: '2026-11-13',
    scopes: ['position', 'watchlist'],
    counts: { collected: 8, delivered: 8, filtered: 0, inserted: 8, updated: 0 },
    sources: [
      { source: 'chan', label: '缠论', status: 'available', as_of: '2026-11-13',
        scanned: 7, messages: 5, notes: [] },
      { source: 'vpa', label: 'VPA', status: 'degraded', as_of: '2026-11-09',
        scanned: 7, messages: 3, notes: ['VPA 最新数据日 2026-11-09 落后于最后交易日 2026-11-13'] },
    ],
    notes: [],
    started_at: '2026-11-14T12:00:00+00:00',
    finished_at: '2026-11-14T12:00:01+00:00',
    duration_ms: 900,
    dry_run: false,
  },
}

vi.mock('../../frontend/src/api/signals', () => ({
  getSignalFeed: vi.fn(async () => signalFixture),
  markSignalsRead: vi.fn(async () => ({ status: 'available', updated: 1 })),
  refreshSignals: vi.fn(async () => signalFixture.latest_delivery),
}))

async function mountCockpit() {
  const wrapper = mount(CockpitView, {
    global: { plugins: [ElementPlus], stubs: { TaskDrawer: true, SecurityTag: true } },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.mocked(getMarketOverview).mockResolvedValue(marketFixture)
})

describe('cockpit view market overview panel', () => {
  it('replaces the single-security snapshot with the market-wide overview', async () => {
    const wrapper = await mountCockpit()
    const text = wrapper.text()

    expect(getMarketOverview).toHaveBeenCalled()
    expect(text).toContain('行情概览')
    expect(text).not.toContain('行情快照')
    expect(text).toContain('A股全市场 · 截至 2026-11-05 · 覆盖 96.0%')
    expect(text).toContain('9.7 分')
    expect(text).toContain('上证')
    expect(text).toContain('上涨 4,867')
    expect(text).toContain('大盘走势良好，积极参与')
    expect(text).toContain('数据截至 2026-11-05')
  })

  it('shows an explicit empty state when the latest session has no bars', async () => {
    vi.mocked(getMarketOverview).mockResolvedValue({
      ...marketFixture,
      coverage: { stock_list: 5809, bars: 0, ratio: 0, status: 'partial' },
      universe: {
        total: 0, up: 0, down: 0, flat: 0,
        limit_up: 0, limit_down: 0, with_previous: 0, median_change_pct: 0,
      },
      distribution: [],
    })
    const wrapper = await mountCockpit()
    expect(wrapper.text()).toContain('最近交易日没有可用的全市场行情')
  })

  it('surfaces backend errors instead of rendering an empty market', async () => {
    vi.mocked(getMarketOverview).mockRejectedValue(new Error('行情接口超时'))
    const wrapper = await mountCockpit()
    expect(wrapper.text()).toContain('行情接口超时')
  })
})

describe('cockpit signal messages', () => {
  it('renders the latest delivered messages with per-source coverage', async () => {
    const wrapper = await mountCockpit()
    const text = wrapper.text()

    expect(getSignalFeed).toHaveBeenCalled()
    expect(text).toContain('信号消息')
    expect(text).toContain('缠论二卖 S2 已确认（持仓）')
    expect(text).toContain('1 条未读')
    expect(text).toContain('VPA')
    expect(text).toContain('降级')
  })

  it('shows an explicit empty state and keeps the manager entry visible', async () => {
    vi.mocked(getSignalFeed).mockResolvedValueOnce({
      ...signalFixture, items: [], total: 0, unread: 0, total_all: 0,
      summary: { total: 0, unread: 0, by_channel: {}, by_scope: {} },
      latest_delivery: null,
    })
    const wrapper = await mountCockpit()
    const text = wrapper.text()
    expect(text).toContain('最近没有信号消息')
    expect(text).toContain('信号管理')
  })
})

describe('cockpit collection ledger', () => {
  it('shows a readable task name, hides the raw id and marks the running row', async () => {
    vi.mocked(getCollectionTasks).mockResolvedValueOnce([{
      _id: 'ad7ea5d2' + 'a'.repeat(24),
      task_id: 'ad7ea5d2' + 'a'.repeat(24),
      status: 'running',
      phase: 'download',
      parameters: {
        start_date: '2026-07-13',
        end_date: '2026-11-10',
        securities: null,
        mode: 'incremental',
        period: 'day',
      },
      created_at: '2026-11-10T08:10:00+00:00',
      updated_at: '2026-11-10T08:20:00+00:00',
      processed: 1820,
      total: 5581,
      succeeded: 1818,
      failed: 2,
    }])
    const wrapper = await mountCockpit()
    const text = wrapper.text()

    expect(text).toContain('日线采集 · 全市场 · 增量更新')
    expect(text).not.toContain('ad7ea5d2')
    expect(wrapper.find('tr.row-active').exists()).toBe(true)
    expect(wrapper.find('.status-tag.is-running').exists()).toBe(true)
  })
})
