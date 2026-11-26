import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ChanVpaInsightPanels from '../../frontend/src/components/strategies/chanvpa/ChanVpaInsightPanels.vue'
import type { ChanVpaInsight } from '../../frontend/src/api/strategies/chanvpa'

const LineChartStub = { template: '<div class="line-stub" />' }

function baseDistribution() {
  return {
    status: 'insufficient_samples', sample_size: 0,
    up_probability: null, down_probability: null, flat_probability: null,
    mean_return: null, median_return: null,
  }
}

function insight(overrides: Partial<ChanVpaInsight> = {}): ChanVpaInsight {
  const horizons = Object.fromEntries(
    ['1', '3', '5', '10', '20'].map(key => [key, {
      horizon: Number(key),
      basis: 'base_rate',
      status: 'insufficient_samples',
      sample_size: 1,
      up_probability: null,
      down_probability: null,
      flat_probability: null,
      mean_return: null,
      median_return: null,
      base: baseDistribution(),
      edge: null,
    }]),
  )
  const base: ChanVpaInsight = {
    status: 'partial',
    security_id: 'SH:601318',
    name: '中国平安',
    as_of: '2026-11-16',
    alerts: {
      as_of: '2026-11-16',
      is_today: true,
      summary: '2026-11-16：严重 0、警告 1、提示 0',
      notes: [],
      items: [
        {
          alert_id: 'observe:x', kind: 'b2_not_executable', severity: 'warning',
          direction: 'bullish', observed_on: '2026-11-13',
          message: '今日确认 B2，但未通过执行门槛：确认日未出现需求增强',
          action: '只观察，不建仓', event_id: 'x',
        },
      ],
    },
    events: {
      as_of: '2026-11-16',
      counts: { total: 1, confirmed: 1, invalidated: 0 },
      items: [{
        event_id: 'x', kind: 'B2', direction: 'bullish',
        observed_on: '2026-11-13', confirmed_on: '2026-11-16',
        status: 'confirmed', status_label: '已确认',
        price_trigger: 10, price_invalidate: 9.5, score: 66, grade: 'C',
        executable: false, reason: '确认日未出现需求增强',
      }],
    },
    backtest: {
      status: 'unavailable',
      reason: '没有通过门槛的可执行 B2 信号，不做资金回测',
      metrics: null, equity_curve: [], trades: [], config: {},
      basis: 'none', signal_count: 0,
    },
    vpa_events: { as_of: '2026-11-16', total: 0, truncated: false, items: [] },
    probabilities: {
      status: 'insufficient_samples',
      as_of: '2026-11-16',
      cohort: 'confirmed_b2', cohort_size: 1, min_samples: 20,
      horizons,
      validation_status: 'in_sample_descriptive_not_oos',
      notes: ['条件样本不足（min_samples=20），已降级为全样本基准率；降级期限：1,3,5,10,20'],
    },
    recommendation: {
      as_of: '2026-11-16',
      state: 'structure_only',
      label: 'B2 结构成立，但未通过执行门槛',
      horizon: 5,
      basis: 'base_rate',
      degraded: true,
      buy_probability: 0.464,
      sell_probability: 0.35,
      flat_probability: 0.186,
      signal_confirmed_on: '2026-11-16',
      score: 66,
      grade: 'C',
      notes: [],
    },
    notes: [],
  }
  return { ...base, ...overrides }
}

function mountPanels(value: ChanVpaInsight | null = insight()) {
  return mount(ChanVpaInsightPanels, {
    props: { insight: value },
    global: { plugins: [ElementPlus], stubs: { LineChart: LineChartStub } },
    attachTo: document.body,
  })
}

describe('chanvpa insight panels', () => {
  it('renders all four blocks and explicit reasons', () => {
    const wrapper = mountPanels()
    const text = wrapper.text()
    expect(text).toContain('今日事件提醒')
    expect(text).toContain('事件明细')
    expect(text).toContain('单股资金回测')
    expect(text).toContain('后续涨跌概率')
    expect(text).toContain('确认日未出现需求增强')
    expect(text).toContain('没有通过门槛的可执行 B2 信号')
    expect(text).toContain('条件样本不足')
    expect(text).toContain('买入概率（上涨）')
    expect(text).toContain('46.40%')
    expect(text).toContain('基准率降级')
    wrapper.unmount()
  })

  it('fills events and backtest with real fallbacks when there is no B2', () => {
    const value = insight({
      events: { as_of: '2026-11-16', counts: { total: 0, confirmed: 0, invalidated: 0 }, items: [] },
      backtest: {
        status: 'unavailable',
        reason: '窗口内没有已确认 B2，无法回测',
        metrics: null, equity_curve: [], trades: [], config: {},
        basis: 'none', signal_count: 0,
        benchmark: { status: 'available', total_return: 0.1234, max_drawdown: 0.0567, bars: 486 },
      },
      vpa_events: {
        as_of: '2026-11-16', total: 2, truncated: false,
        items: [
          { date: '2026-11-10', index: 0, kind: 'upward_price_volume_confirmation', label: '需求', tone: 'up', direction: 'bullish', status: 'confirmed' },
          { date: '2026-11-05', index: 1, kind: 'downward_price_volume_confirmation', label: '供应', tone: 'down', direction: 'bearish', status: 'confirmed' },
        ],
      },
    })
    const wrapper = mountPanels(value)
    const text = wrapper.text()
    expect(text).toContain('无 B2；显示最近 2 条量价事件')
    expect(text).toContain('需求')
    expect(text).toContain('同期买入持有')
    expect(text).toContain('12.34%')
    expect(text).toContain('无可回测 B2')
    wrapper.unmount()
  })

  it('shows an empty state before analysis', () => {
    const wrapper = mountPanels(null)
    expect(wrapper.text()).toContain('尚未分析')
    wrapper.unmount()
  })

  it('renders backtest metrics and equity when available', () => {
    const value = insight({
      backtest: {
        status: 'available',
        metrics: {
          total_return: 0.1234, max_drawdown: 0.0567,
          win_rate: 0.6, trade_count: 5,
        },
        equity_curve: [
          { date: '2026-01-05', equity: 100000 },
          { date: '2026-01-06', equity: 101000 },
        ],
        trades: [], config: {},
      },
    })
    const wrapper = mountPanels(value)
    const text = wrapper.text()
    expect(text).toContain('12.34%')
    expect(text).toContain('5.67%')
    expect(text).toContain('5')
    expect(wrapper.find('.line-stub').exists()).toBe(true)
    wrapper.unmount()
  })
})
