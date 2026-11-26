import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import MarketOverviewView from '../../frontend/src/views/market/MarketOverviewView.vue'
import { getHotSecurities, recordSecurityView } from '../../frontend/src/api/strategies/vpa'

vi.mock('../../frontend/src/api/market', () => ({
  getMarketOverview: vi.fn(async () => ({
    as_of: '2026-11-10',
    coverage: { bars: 5000, stock_list: 5000, ratio: 1, status: 'complete' },
    distribution: [],
    universe: { up: 2500, down: 2000, flat: 500, limit_up: 10, limit_down: 2 },
    yesterday_limit_up: { count: 10, sample: 10, average_change_pct: 1.2, up: 6, down: 4 },
    rating: { score: 5, advice: '震荡', inputs: { up_ratio: 0.5, limit_up: 10, limit_down: 2 } },
    indices: [],
    stocks: {
      total: 1,
      items: [{
        security_id: 'SH:600000', code: '600000', name: '浦发银行', rank: 1,
        price: 10.2, change_pct: 1.2, change: 0.12, amount: 100000000,
        amplitude: 2.1, suspended: false,
      }],
    },
  })),
  getTrendRanking: vi.fn(async () => ({
    as_of: '2026-11-10', computed_at: '2026-11-10T12:00:00+00:00',
    run_id: 'run-1', status: 'completed', stale: false,
    latest_data_date: '2026-11-10', board_kind: 'long_60',
    label: '中期趋势榜', window: 60, min_bars: 65, snapshot_id: 'dev-qfq-canonical',
    params: {}, universe: {
      stock_list: 1, market_stock_list: 5000, eligible: 1, scored: 1,
      strong: 1, excluded: {}, excluded_labels: {},
    },
    history: {}, ranking: {
      total: 1, limit: 20, offset: 0,
      items: [{
        rank: 1, security_id: 'SH:600000', market: 'SH', code: '600000',
        name: '浦发银行', board: 'sh', trend_score: 80, raw_score: 82,
        ema3_score: 80, strong: true, in_strong_list: true, strong_entry: true,
        close: 10.2, amount20: 100000000, ma5: 10.1, ma10: 10, ma20: 9.9,
        ma60: 9.5, suspended_days: 0, gap_days: 0, one_word_days: 0,
        tags: ['强趋势入选'], factors: {
          slope_annual: 0.4, r2: 0.8, er: 0.4, ma_score: 1,
          f1: 0.3, f2: 0.4, f3: 1, f1_rank: 1, f2_rank: 1,
        },
      }],
    },
    methodology: [], warning: '', units: { price: 'CNY', amount: 'CNY' },
  })),
  resolveSecurityName: vi.fn(async () => '浦发银行'),
  getSecurityProfile: vi.fn(async () => ({
    security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行',
    name_decode_status: 'decoded', listing: { source: 'TDX', fetched_at: null },
    industry: null, quote: null, qfq: null, notes: [],
  })),
}))

vi.mock('../../frontend/src/api/strategies/vpa', () => ({
  getHotSecurities: vi.fn(async () => ({
    status: 'available', limit: 30, window_days: 90,
    items: [{
      security_id: 'SH:600000', name: '浦发银行', position_operations: 7,
      last_position_at: '2026-11-05T12:42:15+00:00', views: 47,
      last_viewed_at: '2026-11-11T06:20:15+00:00',
      last_activity_at: '2026-11-11T06:20:15+00:00', models: ['backtest'],
      latest_date: '2026-11-10', latest_close: 10.2, score: 12.11,
    }],
  })),
  recordSecurityView: vi.fn(async () => ({ status: 'completed', security_id: 'SH:600000', view_count: 1 })),
}))

async function mountView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/market', component: MarketOverviewView },
      { path: '/market/kline', component: { template: '<div />' } },
    ],
  })
  await router.push('/market')
  await router.isReady()
  const wrapper = mount(MarketOverviewView, { global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  return { wrapper, router }
}

describe('market self-heating tab', () => {
  beforeEach(() => {
    vi.mocked(recordSecurityView).mockClear()
  })

  it('opens the shared VPA hot list as a tab', async () => {
    const { wrapper } = await mountView()
    const tab = wrapper.findAll('button').find(item => item.text() === '自热股票')
    expect(tab).toBeTruthy()
    await tab!.trigger('click')
    await flushPromises()
    expect(getHotSecurities).toHaveBeenCalledWith(30, 90)
    const text = wrapper.text()
    expect(text).toContain('近90天持仓操作')
    expect(text).toContain('12.11')
    expect(text).toContain('浦发银行')
  })

  it('records a view when a hot or normal stock is opened', async () => {
    const { wrapper, router } = await mountView()
    const tab = wrapper.findAll('button').find(item => item.text() === '自热股票')
    await tab!.trigger('click')
    await flushPromises()
    await wrapper.find('tbody tr.stock-row').trigger('click')
    await flushPromises()
    expect(recordSecurityView).toHaveBeenCalledWith('SH:600000')
    expect(router.currentRoute.value.path).toBe('/market/kline')
  })
})
