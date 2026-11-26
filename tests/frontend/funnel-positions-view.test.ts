import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import { createMemoryHistory, createRouter } from 'vue-router'
import FunnelPositionsView from '../../frontend/src/views/strategies/funnel/FunnelPositionsView.vue'
import { monitorPaperPositions } from '../../frontend/src/api/strategies/funnel'

vi.mock('../../frontend/src/api/accounts', () => ({
  getDeskAccount: vi.fn(async () => ({
    account: { account_cookie: 'funnel_paper', balance: 100000, available: 100000, positions: 1 },
    cash: 100000,
    positions: [{
      security_id: 'SH:600018', instrument_id: 'SH:600018', name: '上港集团',
      quantity: 3500, average_price: 5.66,
      last_price: 5.75, market_value: 20125, float_profit: 315,
    }],
    operations: [],
  })),
}))

vi.mock('../../frontend/src/api/strategies/funnel', () => ({
  listPaperAccounts: vi.fn(async () => [{
    account_cookie: 'funnel_paper', balance: 100000, available: 100000, positions: 1,
  }]),
  listPaperPositions: vi.fn(async () => [
    { task_id: 'pt_a', run_id: 'r1', security_id: 'SH:600018', name: '上港集团',
      signal: 'buy', status: 'pending_entry', quantity: 3500, entry_limit: 5.66,
      stop_price: 5.39, target_price: 6.46, last_bar_at: '2026-11-10 14:00',
      updated_at: '2026-11-11T05:30:00+00:00',
      decision: {
        run_id: 'r1', as_of_date: '2026-11-09',
        signal_created_at: '2026-11-09T13:55:12+00:00', signal: 'buy', status: 'evaluated',
        reasons: ['buy_eligible', 'MACD多头 | 均线多头排列'],
        scores: { total: 62.4, technical: 93.2, probability: 64.02 },
        model_version: 'xgb_test', calibration_version: 'uncalibrated',
        parameter_version: 'v1', production_eligible: false, capacity_pass: true,
        layers_passed: 3, sector: 'QFII重仓', industry: '水上运输业',
        adjustment_anchor: '2026-11-09',
      } },
    { task_id: 'pt_b', run_id: 'r1', security_id: 'SH:600377', name: '宁沪高速',
      signal: 'buy', status: 'open', quantity: 1400, entry_limit: 13.75,
      stop_price: 13.12, target_price: 15.63 },
  ]),
  monitorPaperPositions: vi.fn(async () => ({ filled: 0, closed: 0 })),
  refreshHeldBars: vi.fn(async () => ({ submitted: [] })),
  cancelPaperPosition: vi.fn(),
}))

async function mountView() {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/strategies/funnel/positions', component: FunnelPositionsView },
      { path: '/accounts', component: { template: '<div />' } },
    ],
  })
  await router.push('/strategies/funnel/positions')
  await router.isReady()
  const wrapper = mount(FunnelPositionsView, { global: { plugins: [ElementPlus, router] } })
  await flushPromises()
  return wrapper
}

describe('funnel paper positions page', () => {
  afterEach(() => { document.body.innerHTML = '' })

  it('renders account, tasks, K-line freshness and account positions', async () => {
    const wrapper = await mountView()
    const text = wrapper.text()
    expect(text).toContain('funnel_paper')
    expect(text).toContain('SH:600018')
    expect(text).toContain('上港集团')
    expect(text).toContain('SH:600377')
    expect(text).toContain('宁沪高速')
    expect(text).toContain('待成交')
    expect(text).toContain('2026-11-10 14:00')
    expect(text).toContain('20,125.00')
    expect(text).toContain('更新于')
  })

  it('opens the buy decision drawer with reasons, scores and model', async () => {
    const wrapper = await mountView()
    const button = wrapper.findAll('button').find(item => item.text() === '依据')
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
    const text = `${wrapper.text()} ${document.body.textContent || ''}`
    expect(text).toContain('买入理由')
    expect(text).toContain('buy_eligible')
    expect(text).toContain('MACD多头')
    expect(text).toContain('xgb_test')
    expect(text).toContain('研究观察，未准入')
    expect(text).toContain('62.40')
    wrapper.unmount()
  })

  it('triggers a manual monitor from the page', async () => {
    const wrapper = await mountView()
    const button = wrapper.findAll('button').find(item => item.text() === '立即监控')
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()
    expect(monitorPaperPositions).toHaveBeenCalled()
  })
})
