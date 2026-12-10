import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import BoardView from '../../frontend/src/views/market/BoardView.vue'
import { getBoards } from '../../frontend/src/api/market'

vi.mock('../../frontend/src/api/market', () => ({
  getBoards: vi.fn(),
}))

const ROW = {
  board_id: 'sina:hangye_ZG87',
  board_name: '计算机应用服务业',
  board_type: 'industry' as const,
  board_code: 'hangye_ZG87',
  member_count: 210,
  members_status: 'available' as const,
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
  streak: 3,
  streak_status: 'available' as const,
}

function boardList() {
  return {
    as_of_date: '2026-12-08',
    observed_at: '2026-12-08T08:20:00+00:00',
    dates: ['2026-12-08', '2026-12-07'],
    snapshot: {
      as_of_date: '2026-12-08',
      source: 'sina',
      observed_at: '2026-12-08T08:20:00+00:00',
      run_id: 'bd_run',
      source_quality: 'ok',
      latest_as_of_date: '2026-12-08',
      is_latest: true,
      flow_run_id: 'bf_run',
      flow_as_of_date: '2026-12-08',
      flow_source_quality: 'partial',
      flow_available: true,
      freshness: {
        expected_as_of: '2026-12-08', is_fresh: true, today: '2026-12-09',
        is_trading_day: true, checked_at: '2026-12-09T09:20:00+08:00',
        schedule: '工作日 16:20 采集', calendar_max_date: '2026-12-31',
      },
      defined_boards: 335,
      industry_boards: 154,
      concept_boards: 181,
      with_members: 314,
      with_flow: 318,
      stats: {
        advancing: 120, declining: 150, flat: 48,
        without_flow: 17, without_members: 21, repeated_streak: 68,
      },
    },
    items: [ROW],
    total: 1,
    limit: 20,
    offset: 0,
    units: { net_inflow: 'CNY' },
    notes: ['资金流为新浪板块口径。'],
  }
}

async function mountView(path = '/market/boards') {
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
  const wrapper = mount(BoardView, { global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => {
  vi.mocked(getBoards).mockReset()
  vi.mocked(getBoards).mockResolvedValue(boardList())
})

describe('board view', () => {
  it('renders the ranking table and snapshot stats', async () => {
    const { wrapper } = await mountView()
    expect(wrapper.text()).toContain('板块行情')
    expect(wrapper.text()).toContain('计算机应用服务业')
    expect(wrapper.text()).toContain('335')
    expect(wrapper.text()).toContain('资金流为新浪板块口径')
    expect(vi.mocked(getBoards)).toHaveBeenCalledWith(
      expect.objectContaining({
        boardType: 'all', sort: 'net_inflow', order: 'desc',
        hasFlow: false, hasMembers: false, offset: 0,
      }),
      expect.anything(),
    )
  })

  it('takes filters from the URL on load', async () => {
    await mountView('/market/boards?type=concept&sort=pct_change&order=asc&flow=1&page=2')
    expect(vi.mocked(getBoards).mock.calls.at(-1)?.[0]).toMatchObject({
      boardType: 'concept', sort: 'pct_change', order: 'asc',
      hasFlow: true, hasMembers: false, offset: 20,
    })
  })

  it('writes type, filter and search changes back to the URL', async () => {
    const { wrapper, router } = await mountView()
    const tabs = wrapper.findAll('.board-tab')
    await tabs[1].trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.type).toBe('industry')
    expect(vi.mocked(getBoards).mock.calls.at(-1)?.[0]).toMatchObject({
      boardType: 'industry',
    })

    await wrapper.find('.filter-chip').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.flow).toBe('1')
    expect(vi.mocked(getBoards).mock.calls.at(-1)?.[0]).toMatchObject({ hasFlow: true })

    const input = wrapper.find('input[placeholder="搜索板块名称或代码"]')
    await input.setValue('hangye_ZG87')
    await wrapper.find('.board-toolbar button').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.q).toBe('hangye_ZG87')
  })

  it('opens the board detail route when a row is clicked', async () => {
    const { wrapper, router } = await mountView()
    await wrapper.find('.board-row').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('market-board')
    expect(router.currentRoute.value.params.boardCode).toBe('hangye_ZG87')
  })

  it('shows the consecutive inflow column and sorts by it', async () => {
    const { wrapper, router } = await mountView()
    expect(wrapper.text()).toContain('连续净流入')
    expect(wrapper.text()).toContain('3 天')
    const header = wrapper.findAll('th').find(item => item.text().includes('连续净流入'))
    expect(header).toBeTruthy()
    await header!.trigger('click')
    await flushPromises()
    await flushPromises()
    expect(router.currentRoute.value.query.sort).toBe('streak')
    expect(vi.mocked(getBoards).mock.calls.at(-1)?.[0]).toMatchObject({ sort: 'streak' })
  })

  it('shows an explicit error state when the endpoint fails', async () => {
    vi.mocked(getBoards).mockRejectedValue(new Error('板块接口不可用'))
    const { wrapper } = await mountView()
    expect(wrapper.text()).toContain('板块接口不可用')
  })
})
