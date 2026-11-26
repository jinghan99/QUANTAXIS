import { describe, expect, it } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import BacktestForm from '../../frontend/src/components/strategies/vpa/BacktestForm.vue'
import type { VpaDefaults } from '../../frontend/src/api/strategies/vpa'

function defaults(startDate: string): VpaDefaults {
  return {
    security_id: 'SH:600000',
    start_date: startDate,
    end_date: '2026-11-06',
    parameters: { version: 'vpa_v2' },
    policy: {
      default_initial_cash: '100000.00',
      default_maximum_position_fraction: '0.20',
      maximum_holding_sessions: 20,
      stamp_policy_window: ['2023-08-28', '2026-12-31'],
      costs: {
        commission_rate: '0.0003', minimum_commission: '5.00', transfer_rate: '0.00001',
        sell_stamp_rate: '0.0005', slippage_bps: '5',
      },
    },
  }
}

function submitted(wrapper: ReturnType<typeof mount>) {
  return (wrapper.emitted('submit') ?? []) as unknown[][]
}

describe('VPA backtest form costs window', () => {
  it('raises the default trade start to the admitted stamp window', async () => {
    const wrapper = mount(BacktestForm, {
      props: { defaults: defaults('2020-01-02') },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    const input = wrapper.find('input')
    expect((input.element as HTMLInputElement).value).toBe('2023-08-28')
    expect(wrapper.text()).toContain('费用政策准入区间')
    expect(wrapper.text()).toContain('2023-08-28')
    expect(wrapper.text()).toContain('2026-12-31')
  })

  it('keeps a later default start and submits the explicit costs', async () => {
    const wrapper = mount(BacktestForm, {
      props: { defaults: defaults('2025-01-02') },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    expect((wrapper.find('input').element as HTMLInputElement).value).toBe('2025-01-02')
    const button = wrapper.findAll('button').find(item => item.text().includes('提交资金回测'))
    expect(button).toBeTruthy()
    await button!.trigger('click')
    expect(submitted(wrapper).length).toBe(1)
    const body = submitted(wrapper)[0][0] as Record<string, unknown>
    expect(body.trade_start).toBe('2025-01-02')
    expect((body.costs as Record<string, string>).sell_stamp_rate).toBe('0.0005')
  })

  it('blocks an earlier trade start locally instead of calling the backend', async () => {
    const wrapper = mount(BacktestForm, {
      props: { defaults: defaults('2023-08-28') },
      global: { plugins: [ElementPlus] },
    })
    await flushPromises()
    const vm = wrapper.vm as unknown as { form: { trade_start: string } }
    vm.form.trade_start = '2020-01-02'
    await wrapper.vm.$nextTick()
    const button = wrapper.findAll('button').find(item => item.text().includes('提交资金回测'))
    await button!.trigger('click')
    await flushPromises()
    expect(submitted(wrapper).length).toBe(0)
    expect(wrapper.text()).toContain('费用政策仅准入 2023-08-28 起的交易起始日')
  })
})
