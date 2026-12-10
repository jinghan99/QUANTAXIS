import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import SecurityBoardsPanel from '../../frontend/src/components/market/SecurityBoardsPanel.vue'
import { getSecurityBoards } from '../../frontend/src/api/market'

vi.mock('../../frontend/src/api/market', () => ({
  getSecurityBoards: vi.fn(),
}))

function response() {
  return {
    security_id: 'SH:600000',
    as_of_date: '2026-12-08',
    snapshot: {
      as_of_date: '2026-12-08', source: 'sina', observed_at: null,
      run_id: null, source_quality: 'ok', latest_as_of_date: '2026-12-08',
      is_latest: true, flow_run_id: null, flow_as_of_date: null,
      flow_source_quality: null, flow_available: false, freshness: null,
      dates: ['2026-12-08'],
    },
    industry: [{
      board_id: 'sina:hangye_ZI01', board_name: '银行业', board_type: 'industry',
      board_code: 'hangye_ZI01', member_count: 42,
      members_status: 'available', pct_change: 1.2, net_inflow: 300000000,
      net_inflow_ratio_pct: 5.1, amount: 1000000000, flow_score: 57.5,
      flow_status: 'available', trade_date: null, trade_date_source: 'not_reported',
      coverage_ratio: 1, provider: 'sina.MoneyFlow.ssl_bkzj_bk', source_quality: 'partial',
    }],
    concept: [{
      board_id: 'sina:gn_1', board_name: '融资融券', board_type: 'concept',
      board_code: 'gn_1', member_count: 400,
      members_status: 'available', pct_change: 0.5, net_inflow: -120000000,
      net_inflow_ratio_pct: 1.2, amount: 2000000000, flow_score: 47,
      flow_status: 'available', trade_date: null, trade_date_source: 'not_reported',
      coverage_ratio: 1, provider: 'sina.MoneyFlow.ssl_bkzj_bk', source_quality: 'partial',
    }],
    total: 2,
    notes: [],
  }
}

async function mountPanel() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div />' } },
      { path: '/market/boards/:boardCode', name: 'market-board', component: { template: '<div />' } },
    ],
  })
  await router.push('/')
  await router.isReady()
  const wrapper = mount(SecurityBoardsPanel, {
    props: { security: 'SH:600000' },
    global: { plugins: [ElementPlus, router] },
  })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => {
  vi.mocked(getSecurityBoards).mockReset()
  vi.mocked(getSecurityBoards).mockResolvedValue(response())
})

describe('security boards panel', () => {
  it('renders industry and concept groups with links', async () => {
    const { wrapper } = await mountPanel()
    expect(wrapper.text()).toContain('所属板块')
    expect(wrapper.text()).toContain('银行业')
    expect(wrapper.text()).toContain('融资融券')
    expect(wrapper.text()).toContain('行业 1')
    expect(wrapper.text()).toContain('概念 1')

    const link = wrapper.findAll('.board-item')[0]
    await link.trigger('click')
    await flushPromises()
    expect(vi.mocked(getSecurityBoards)).toHaveBeenCalledWith(
      expect.objectContaining({ security: 'SH:600000' }),
      expect.anything(),
    )
  })

  it('opens the board detail route from a chip', async () => {
    const { wrapper, router } = await mountPanel()
    await wrapper.findAll('.board-item')[0].trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('market-board')
    expect(router.currentRoute.value.params.boardCode).toBe('hangye_ZI01')
  })

  it('reloads when the security changes', async () => {
    const { wrapper } = await mountPanel()
    vi.mocked(getSecurityBoards).mockClear()
    await wrapper.setProps({ security: 'SZ:000001' })
    await flushPromises()
    expect(vi.mocked(getSecurityBoards)).toHaveBeenCalledWith(
      expect.objectContaining({ security: 'SZ:000001' }),
      expect.anything(),
    )
  })

  it('shows an explicit empty state when no boards are collected', async () => {
    vi.mocked(getSecurityBoards).mockResolvedValue({
      ...response(), industry: [], concept: [], total: 0,
    })
    const { wrapper } = await mountPanel()
    expect(wrapper.text()).toContain('该证券暂无已采集板块归属')
  })

  it('shows the API error instead of an empty table', async () => {
    vi.mocked(getSecurityBoards).mockRejectedValue(new Error('板块归属接口不可用'))
    const { wrapper } = await mountPanel()
    expect(wrapper.text()).toContain('板块归属接口不可用')
  })
})
