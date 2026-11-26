import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import MarketOverviewView from '../../frontend/src/views/market/MarketOverviewView.vue'
import { getTrendRanking } from '../../frontend/src/api/market'

const trendPayload = {
  as_of: '2026-11-25',
  computed_at: '2026-11-25T12:00:00+00:00',
  run_id: 'run-1',
  status: 'completed',
  stale: false,
  latest_data_date: '2026-11-25',
  board_kind: 'long_60',
  label: '中期趋势榜',
  window: 60,
  min_bars: 65,
  snapshot_id: 'dev-qfq-canonical',
  params: {},
  universe: {
    stock_list: 5000, market_stock_list: 5582, eligible: 4500, scored: 4400,
    strong: 12, excluded: { st: 197, liquidity: 300 }, excluded_labels: {
      st: 'ST/退市整理', liquidity: '流动性不足',
    },
  },
  history: { ema_days: 1, hysteresis_available: true },
  ranking: {
    total: 1, limit: 20, offset: 0,
    items: [{
      rank: 1, security_id: 'SH:600000', market: 'SH', code: '600000',
      name: '浦发银行', board: 'sh', trend_score: 80, raw_score: 82,
      ema3_score: 80, strong: true, in_strong_list: true, strong_entry: true,
      close: 10.2, amount20: 100000000, ma5: 10.1, ma10: 10, ma20: 9.9,
      ma60: 9.5, suspended_days: 0, gap_days: 0, one_word_days: 0,
      tags: ['强趋势入选', '稳步上行(R²≥0.8)'], factors: {
        slope_annual: 0.4, r2: 0.8, er: 0.4, ma_score: 1,
        f1: 0.3, f2: 0.4, f3: 1, f1_rank: 1, f2_rank: 1,
      },
    }],
  },
  methodology: ['因子 1：60 日对数价格回归斜率 × R²'],
  warning: '',
  units: { price: 'CNY', amount: 'CNY' },
}

vi.mock('../../frontend/src/api/market', () => ({
  getMarketOverview: vi.fn(async () => ({
    as_of: '2026-11-25',
    coverage: { bars: 5000, stock_list: 5000, ratio: 1, status: 'complete' },
    distribution: [],
    universe: { up: 2500, down: 2000, flat: 500, limit_up: 10, limit_down: 2 },
    yesterday_limit_up: { count: 10, sample: 10, average_change_pct: 1.2, up: 6, down: 4 },
    rating: { score: 5, advice: '震荡', inputs: { up_ratio: 0.5, limit_up: 10, limit_down: 2 } },
    indices: [],
    stocks: { total: 0, items: [] },
  })),
  getTrendRanking: vi.fn(async () => trendPayload),
  resolveSecurityName: vi.fn(async () => '浦发银行'),
  getSecurityProfile: vi.fn(async () => ({
    security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行',
    name_decode_status: 'decoded', listing: { source: 'TDX', fetched_at: null },
    industry: null, quote: null, qfq: null, notes: [],
  })),
}))

vi.mock('../../frontend/src/api/strategies/vpa', () => ({
  getHotSecurities: vi.fn(async () => ({ items: [] })),
  recordSecurityView: vi.fn(async () => ({ status: 'completed' })),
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
  return wrapper
}

describe('market trend ranking tab', () => {
  beforeEach(() => {
    vi.mocked(getTrendRanking).mockClear()
  })

  it('opens the long board and renders scores, tags and filters', async () => {
    const wrapper = await mountView()
    const tab = wrapper.findAll('button').find(item => item.text() === '趋势榜')
    expect(tab).toBeTruthy()
    await tab!.trigger('click')
    await flushPromises()

    expect(getTrendRanking).toHaveBeenCalledWith(expect.objectContaining({
      board_kind: 'long_60', board: 'all', min_score: 0, strong_only: false,
    }), expect.anything())
    const text = wrapper.text()
    expect(text).toContain('中期趋势（60 日）')
    expect(text).toContain('浦发银行')
    expect(text).toContain('80.00')
    expect(text).toContain('强趋势入选')
    expect(text).toContain('剔除统计')
  })

  it('switches to the 20-day launch board', async () => {
    const wrapper = await mountView()
    const tab = wrapper.findAll('button').find(item => item.text() === '趋势榜')
    await tab!.trigger('click')
    await flushPromises()

    const launch = wrapper.findAll('input[type="radio"]')
      .find(item => (item.element as HTMLInputElement).value === 'launch_20')
    expect(launch).toBeTruthy()
    await launch!.setValue(true)
    await flushPromises()
    expect(getTrendRanking).toHaveBeenCalledWith(expect.objectContaining({
      board_kind: 'launch_20', board: 'all',
    }), expect.anything())
  })
})
