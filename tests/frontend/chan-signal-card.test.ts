import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ChanSignalCard from '../../frontend/src/components/market/ChanSignalCard.vue'
import type { ChanChart } from '../../frontend/src/api/strategies/chan'

const global = { plugins: [ElementPlus] }

function chart(overrides: Partial<ChanChart> = {}): ChanChart {
  return {
    meta: {
      schema_version: 1, symbol: 'SH600000', freq: 'D',
      params_hash: 'abcdef1234567890', state: 'available', notes: [],
      bars: 3, adjustment: 'qfq',
      source: {
        adjustment: 'qfq', snapshot_id: 'dev-qfq-canonical', coverage: 'full',
        first_date: '2020-01-02', last_date: '2026-11-13',
      },
    },
    bars: [
      { dt: '2026-11-11 00:00:00', open: 10, high: 11, low: 9, close: 10.5, vol: 100 },
      { dt: '2026-11-12 00:00:00', open: 10.5, high: 11.2, low: 10.2, close: 11, vol: 110 },
      { dt: '2026-11-13 00:00:00', open: 11, high: 11.5, low: 10.8, close: 11.3, vol: 120 },
    ],
    fx: [], bi: [], xd: [], zs: [], trends: [], hist: [],
    signals: [{
      uid: 'sig-1', type: 'B3', direction: 1, dt: '2026-11-06 00:00:00',
      price_trigger: 10.5, price_invalidate: 9.8, strength: 0.72, grade: 'strong',
      status: 'pending', dt_confirm: '2026-11-11 00:00:00',
    }],
    ...overrides,
  }
}

describe('chan signal card', () => {
  it('shows the latest signal, confirmation status and structure window', () => {
    const wrapper = mount(ChanSignalCard, {
      props: { chan: chart() }, global,
    })
    const text = wrapper.text()
    expect(text).toContain('缠论信号')
    expect(text).toContain('三买')
    expect(text).toContain('看多')
    expect(text).toContain('已确认')
    expect(text).toContain('10.50')
    expect(text).toContain('9.80')
    expect(text).toContain('前复权')
    expect(text).toContain('2020-01-02 → 2026-11-13')
  })

  it('keeps pending signals pending and explains the raw/qfq basis', () => {
    const pending = chart({
      signals: [{
        uid: 'sig-2', type: 'B2', direction: 1, dt: '2026-11-13 00:00:00',
        price_trigger: 11, price_invalidate: 10, strength: 0.5, grade: 'normal',
        status: 'pending', dt_confirm: null,
      }],
      meta: {
        ...chart().meta, adjustment: 'raw', source: { adjustment: 'raw' },
      },
    })
    const wrapper = mount(ChanSignalCard, { props: { chan: pending }, global })
    expect(wrapper.text()).toContain('二买')
    expect(wrapper.text()).toContain('待确认')
    expect(wrapper.text()).toContain('不复权')
  })

  it('shows an explicit empty state instead of pretending there are signals', () => {
    const wrapper = mount(ChanSignalCard, {
      props: { chan: chart({ signals: [] }) }, global,
    })
    expect(wrapper.text()).toContain('缠论信号')
    expect(wrapper.text()).toContain('当前结构窗口没有缠论买卖点')
    expect(wrapper.text()).not.toContain('买入')
  })

  it('renders the upstream error without faking success', () => {
    const wrapper = mount(ChanSignalCard, {
      props: { chan: null, error: '缠论结构服务返回 503' }, global,
    })
    expect(wrapper.text()).toContain('缠论结构服务返回 503')
  })
})
