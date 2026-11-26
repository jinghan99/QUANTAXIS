import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import FunnelRunView from '../../frontend/src/views/strategies/funnel/FunnelRunView.vue'
import { createPaperPosition, getCandidates, getPitAudit, getRun } from '../../frontend/src/api/strategies/funnel'

const RUN_ID = 'b470372f690141a4a752c36fd44215f7'

vi.mock('../../frontend/src/api/strategies/funnel', () => ({
  getRun: vi.fn(async () => ({
    run_id: 'b470372f690141a4a752c36fd44215f7',
    status: 'partial',
    phase: 'finished',
    parameters: { as_of_date: '2026-11-06', target_date: '2026-11-07', budget_yuan: '100000' },
    processed: 4762,
    total: 4762,
    result: { signal_counts: { buy: 0, watch: 40, skip: 4722 } },
  })),
  getCandidates: vi.fn(async () => ({ items: [{
    security_id: 'SH:600018', name: '上港集团', signal: 'watch', status: 'evaluated',
    sector: 'QFII重仓', scores: { total: 62.4, probability: 64.0 },
    details: { adjusted_price_plan: { entry_price: 5.66, stop_loss: 5.39, target_price: 6.46 } },
  }], total: 40 })),
  getLogs: vi.fn(async () => ({ items: [], next: 0 })),
  cancelRun: vi.fn(),
  getBacktestSummary: vi.fn(async () => ({
    total_rows: 2, matured_rows: 1, pending: { pending: 1 },
    groups: [{
      signal: 'watch', horizon: 1, n: 1, wins: 1, win_rate: 1,
      win_rate_ci95: [1, 1], average_net_return: 0.0184, median_net_return: 0.015,
      profit_factor: 9.24, benchmark_n: 1, excess_win_rate: 1,
      average_excess_return: 0.0295,
    }],
  })),
  refreshBacktest: vi.fn(),
  getPitAudit: vi.fn(async () => ({
    run_id: 'b470372f690141a4a752c36fd44215f7', as_of_date: '2026-11-06',
    data_mode: 'pit', status: 'ready', ready: true, components: [], blocking_reasons: [],
  })),
  listPaperPositions: vi.fn(async () => []),
  listPaperAccounts: vi.fn(async () => [
    { account_cookie: 'funnel_paper', balance: 100000, available: 99000, positions: 0 },
  ]),
  createPaperPosition: vi.fn(async () => ({
    task_id: 'pt_' + 'a'.repeat(32), run_id: 'b470372f690141a4a752c36fd44215f7',
    security_id: 'SH:600018', status: 'pending_entry', quantity: 100,
  })),
  cancelPaperPosition: vi.fn(),
  refreshHeldBars: vi.fn(async () => ({ submitted: [] })),
}))

async function mountRunView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/strategies/funnel', component: { template: '<div />' } },
      { path: '/strategies/funnel/runs/:id', component: FunnelRunView },
    ],
  })
  await router.push(`/strategies/funnel/runs/${RUN_ID}`)
  await router.isReady()
  const wrapper = mount(FunnelRunView, { global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  return wrapper
}

describe('funnel run default tab', () => {
  it('opens the watch tab when there is no buy signal but watches exist', async () => {
    const wrapper = await mountRunView()
    expect(getRun).toHaveBeenCalledWith(RUN_ID)
    expect(getCandidates).toHaveBeenCalledWith(RUN_ID, expect.objectContaining({ signal: 'watch' }))
    const watchTab = wrapper.findAll('.signal-tab').find(tab => tab.text().includes('观察候选'))
    expect(watchTab?.classes()).toContain('active')
    expect(wrapper.text()).toContain('前向跟踪统计')
    expect(wrapper.text()).toContain('100.00%')
    expect(wrapper.text()).toContain('严格 PIT 审计通过')
  })

  it('shows the add-to-paper button for a watch candidate', async () => {
    const wrapper = await mountRunView()
    const add = wrapper.findAll('button').find(item => item.text() === '加入回测持仓')
    expect(add).toBeTruthy()
  })

  it('shows a pending PIT audit for a running scan', async () => {
    vi.mocked(getPitAudit).mockResolvedValueOnce({
      run_id: 'b470372f690141a4a752c36fd44215f7', as_of_date: '2026-11-06',
      data_mode: 'pit', status: 'pending', ready: false,
      components: [], blocking_reasons: ['run is still running'],
    })
    const wrapper = await mountRunView()
    expect(wrapper.text()).toContain('严格 PIT 审计待完成')
  })
})

describe('funnel candidate price plan columns', () => {
  async function firstRowCells(wrapper: Awaited<ReturnType<typeof mountRunView>>): Promise<string[]> {
    const table = wrapper.findAll('.quant-table')[0]
    return table.findAll('tbody tr')[0].findAll('td').map(cell => cell.text())
  }

  it('shows the entry, stop-loss and target prices from the QFQ plan', async () => {
    const wrapper = await mountRunView()
    const headers = wrapper.findAll('.quant-table')[0].findAll('th').map(cell => cell.text())
    expect(headers).toContain('建议入手价')
    expect(headers).toContain('止损价')
    expect(headers).toContain('止盈价')
    // #, 证券, 信号, 总分, 概率, 行业 → 三价 → 状态, 操作
    expect((await firstRowCells(wrapper)).slice(6, 9)).toEqual(['5.66', '5.39', '6.46'])
    expect(wrapper.text()).toContain('计划价为前复权（QFQ）研究口径，非可成交价')
  })

  it('renders a dash when a candidate carries no price plan', async () => {
    vi.mocked(getCandidates).mockResolvedValueOnce({
      total: 1,
      items: [{
        security_id: 'SH:600018', name: '上港集团', signal: 'watch', status: 'evaluated',
        sector: 'QFII重仓', scores: { total: 62.4, probability: 64.0 }, details: {},
      }],
    } as Awaited<ReturnType<typeof getCandidates>>)
    const wrapper = await mountRunView()
    expect((await firstRowCells(wrapper)).slice(6, 9)).toEqual(['—', '—', '—'])
  })
})
