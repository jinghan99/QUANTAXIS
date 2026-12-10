import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import BoardDetailView from '../../frontend/src/views/market/BoardDetailView.vue'
import {
  getBoardFlowHistory, getBoardMembers, getSecurityProfile, resolveSecurityName,
} from '../../frontend/src/api/market'

vi.mock('../../frontend/src/api/market', () => ({
  getBoardMembers: vi.fn(),
  getBoardFlowHistory: vi.fn(),
  getSecurityProfile: vi.fn(async () => ({
    security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行',
    name_decode_status: 'decoded', listing: { source: 'TDX', fetched_at: null },
    industry: null, quote: null, qfq: null, notes: [],
  })),
  resolveSecurityName: vi.fn(async () => '浦发银行'),
}))

function historyResponse(overrides: Record<string, unknown> = {}) {
  const points = [
    { date: '2026-12-07', net_inflow: 100000000, pct_change: 1.0, flow_score: 60, source_quality: 'partial' },
    { date: '2026-12-08', net_inflow: 200000000, pct_change: 2.0, flow_score: 65, source_quality: 'partial' },
  ]
  return {
    board: {
      board_id: 'sina:hangye_ZG87', board_name: '计算机应用服务业',
      board_type: 'industry' as const, board_code: 'hangye_ZG87', source: 'sina',
    },
    days: 30,
    status: 'available' as const,
    reason: null,
    streak: 2,
    streak_status: 'available' as const,
    observations: 2,
    distinct_values: 2,
    points,
    summary: { latest: points[1], max_inflow: 200000000, min_inflow: 100000000, net_inflow_sum: 300000000 },
    notes: [],
    units: { net_inflow: 'CNY' },
    ...overrides,
  }
}

function membersResponse(overrides: Record<string, unknown> = {}) {
  return {
    board: {
      board_id: 'sina:hangye_ZG87',
      board_name: '计算机应用服务业',
      board_type: 'industry' as const,
      board_code: 'hangye_ZG87',
      source: 'sina',
      member_count: 137,
      members_status: 'available' as const,
      members_source_quality: 'ok',
      pct_change: 3.49,
      net_inflow: 6630547748.16,
      net_inflow_ratio_pct: 12.85,
      amount: 49805946155.26,
      flow_score: 75,
      flow_status: 'available' as const,
      trade_date: null,
      trade_date_source: 'not_reported',
      coverage_ratio: 1,
      provider: 'sina.MoneyFlow.ssl_bkzj_bk',
      source_quality: 'partial',
    },
    as_of_date: '2026-12-08',
    snapshot: {
      as_of_date: '2026-12-08',
      source: 'sina',
      observed_at: '2026-12-08T08:20:00+00:00',
      run_id: 'bd_123456',
      source_quality: 'ok',
      latest_as_of_date: '2026-12-08',
      is_latest: true,
      flow_run_id: 'bf_654321',
      flow_as_of_date: '2026-12-08',
      flow_source_quality: 'partial',
      flow_available: true,
      freshness: {
        expected_as_of: '2026-12-08', is_fresh: true, today: '2026-12-09',
        is_trading_day: true, checked_at: '2026-12-09T09:20:00+08:00',
        schedule: '工作日 16:20 采集', calendar_max_date: '2026-12-31',
      },
      dates: ['2026-12-08', '2026-12-07'],
    },
    members_status: 'available' as const,
    items: [{
      security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行',
      quote: {
        date: '2026-12-08', close: 10.2, change_pct: 1.2,
        amount: 123000000, suspended: false, source: 'TDX',
      },
      industry: { board_id: 'sina:hangye_ZI01', board_name: '银行业' },
    }],
    total: 1,
    limit: 20,
    offset: 0,
    notes: [],
    ...overrides,
  }
}

async function mountDetail(path = '/market/boards/hangye_ZG87') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/market/boards', name: 'market-boards', component: { template: '<div />' } },
      { path: '/market/boards/:boardCode', name: 'market-board', component: { template: '<div />' } },
    ],
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(BoardDetailView, {
    global: {
      plugins: [ElementPlus, router],
      stubs: { LineChart: { template: '<div class="line-stub" />' } },
    },
  })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => {
  vi.mocked(getBoardMembers).mockReset()
  vi.mocked(getBoardMembers).mockResolvedValue(membersResponse())
  vi.mocked(getBoardFlowHistory).mockReset()
  vi.mocked(getBoardFlowHistory).mockResolvedValue(historyResponse())
  vi.mocked(getSecurityProfile).mockResolvedValue({
    security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行',
    name_decode_status: 'decoded', listing: { source: 'TDX', fetched_at: null },
    industry: null, quote: null, qfq: null, notes: [],
  })
  vi.mocked(resolveSecurityName).mockResolvedValue('浦发银行')
})

describe('board detail view', () => {
  it('shows node information and member industry', async () => {
    const { wrapper } = await mountDetail()
    expect(wrapper.text()).toContain('节点信息')
    expect(wrapper.text()).toContain('bd_123456')
    expect(wrapper.text()).toContain('bf_654321')
    expect(wrapper.text()).toContain('sina.MoneyFlow.ssl_bkzj_bk')
    expect(wrapper.text()).toContain('银行业')
    expect(wrapper.text()).toContain('已到位')
    expect(wrapper.text()).toContain('资金流历史')
    expect(wrapper.text()).toContain('2 天')
    expect(wrapper.find('.line-stub').exists()).toBe(true)
    expect(vi.mocked(getBoardMembers)).toHaveBeenCalledWith(
      expect.objectContaining({
        boardCode: 'hangye_ZG87', sort: 'code', order: 'asc',
      }),
      expect.anything(),
    )
  })

  it('sorts members by quote fields through the API', async () => {
    const { wrapper } = await mountDetail()
    const header = wrapper.findAll('th').find(item => item.text().includes('涨跌幅'))
    expect(header).toBeTruthy()
    await header!.trigger('click')
    await flushPromises()
    expect(vi.mocked(getBoardMembers).mock.calls.at(-1)?.[0]).toMatchObject({
      boardCode: 'hangye_ZG87', sort: 'change_pct', order: 'desc', offset: 0,
    })
  })

  it('hides the chart when the source repeats the same flow value', async () => {
    vi.mocked(getBoardFlowHistory).mockResolvedValue(historyResponse({
      status: 'repeated',
      reason: '来源在 24 个快照中返回相同的资金流值，历史趋势不可用；请以单日快照为准。',
      streak: null,
      streak_status: 'repeated',
    }))
    const { wrapper } = await mountDetail()
    expect(wrapper.text()).toContain('来源在 24 个快照中返回相同的资金流值')
    expect(wrapper.find('.line-stub').exists()).toBe(false)
  })

  it('warns when the snapshot is stale', async () => {
    vi.mocked(getBoardMembers).mockResolvedValue(membersResponse({
      snapshot: {
        ...membersResponse().snapshot,
        freshness: { ...membersResponse().snapshot.freshness, is_fresh: false, expected_as_of: '2026-12-09' },
      },
    }))
    const { wrapper } = await mountDetail()
    expect(wrapper.text()).toContain('数据滞后')
    expect(wrapper.text()).toContain('2026-12-09')
  })

  it('opens the industry board when its link is clicked', async () => {
    const { wrapper, router } = await mountDetail()
    const link = wrapper.find('.industry-link')
    expect(link.exists()).toBe(true)
    await link.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('market-board')
    expect(router.currentRoute.value.params.boardCode).toBe('hangye_ZI01')
  })
})
