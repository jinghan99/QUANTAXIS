import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import FunnelView from '../../frontend/src/views/strategies/funnel/FunnelView.vue'
import { createRun } from '../../frontend/src/api/strategies/funnel'
import { ApiError } from '../../frontend/src/shared/api/client'
import { shiftDays, todayIsoShanghai } from '../../frontend/src/shared/utils/dates'

const mocks = vi.hoisted(() => ({
  runs: [{
    run_id: 'b470372f690141a4a752c36fd44215f7',
    status: 'running',
    phase: 'loading',
    parameters: { as_of_date: '2026-11-06', target_date: '2026-11-07', budget_yuan: '100000' },
    processed: 0,
    total: 0,
    created_at: '2026-11-08T13:18:25.786705+00:00',
    signal_counts: {},
  }],
}))

vi.mock('../../frontend/src/api/strategies/funnel', () => ({
  getDefaults: vi.fn(async () => ({
    as_of_date: '2026-11-06', target_date: '2026-11-07',
    latest_trade_date: '2026-11-24', parameter_version: 'fixture_v1',
  })),
  listRuns: vi.fn(async () => mocks.runs),
  listModels: vi.fn(async () => ({ active: null })),
  createRun: vi.fn(),
  cancelRun: vi.fn(),
  getPreflight: vi.fn(),
  getLogs: vi.fn(async () => ({ items: [], next: 0 })),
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
}))

async function mountView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/strategies/funnel', component: { template: '<div />' } },
      { path: '/strategies/funnel/runs/:id', component: { template: '<div />' } },
    ],
  })
  await router.push('/strategies/funnel')
  await router.isReady()
  const wrapper = mount(FunnelView, { global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  return { wrapper, router }
}

describe('funnel run log entry', () => {
  beforeEach(() => {
    vi.mocked(createRun).mockReset()
  })

  it('renders an explicit log button per run row and opens the run', async () => {
    const { wrapper, router } = await mountView()
    expect(wrapper.text()).toContain('前向回测统计')
    expect(wrapper.text()).toContain('100.00%')
    const button = wrapper.findAll('button').find(item => item.text() === '查看日志')
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath)
      .toBe(`/strategies/funnel/runs/${mocks.runs[0].run_id}`)
  })

  it('opens the active run from the in-progress banner', async () => {
    const { wrapper, router } = await mountView()
    const button = wrapper.findAll('button').find(item => item.text() === '查看运行日志')
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath)
      .toBe(`/strategies/funnel/runs/${mocks.runs[0].run_id}`)
  })

  it('opens the active run when a second submission conflicts', async () => {
    vi.mocked(createRun).mockRejectedValueOnce(new ApiError('already active', 409, null))
    const { wrapper, router } = await mountView()
    const start = wrapper.findAll('button').find(item => item.text() === '开始漏斗扫描')
    expect(start).toBeTruthy()
    await start!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.fullPath)
      .toBe(`/strategies/funnel/runs/${mocks.runs[0].run_id}`)
  })

  it('defaults the target observation date to the latest trade date', async () => {
    const { wrapper } = await mountView()
    const pickers = wrapper.findAllComponents({ name: 'ElDatePicker' })
    expect(pickers).toHaveLength(2)
    expect(pickers[0].props('modelValue')).toBe('2026-11-06')
    expect(pickers[1].props('modelValue')).toBe('2026-11-24')
  })

  it('disables future dates in both date pickers', async () => {
    const { wrapper } = await mountView()
    const pickers = wrapper.findAllComponents({ name: 'ElDatePicker' })
    for (const picker of pickers) {
      const disabledDate = picker.props('disabledDate') as (value: Date) => boolean
      const today = todayIsoShanghai()
      const tomorrow = shiftDays(today, 1)
      expect(disabledDate(new Date(`${tomorrow}T12:00:00`))).toBe(true)
      expect(disabledDate(new Date(`${today}T12:00:00`))).toBe(false)
    }
  })
})
