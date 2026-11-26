import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ChanInsightPanels from '../../frontend/src/components/strategies/chan/ChanInsightPanels.vue'
import type { ChanInsight } from '../../frontend/src/api/strategies/chan'

const LineChartStub = { template: '<div class="line-stub" />' }

function insight(overrides: Partial<ChanInsight> = {}): ChanInsight {
  const base: ChanInsight = {
    status: 'available',
    meta: {
      symbol: 'SH600000', freq: 'D', basis: 'bi', params_hash: 'abc123',
      start: '2025-01-01', end: '2026-11-12', history_start: '2020-01-02',
      history_end: '2026-11-12', history_bars: 1662, window_bars: 450,
      as_of: '2026-11-12', state: 'available', notes: [], generated_at: '2026-11-12T22:00:00',
    },
    events: {
      count: 2,
      items: [
        {
          event_id: 'SIG-b1', kind: 'B1', direction: 'bullish',
          observed_on: '2026-09-24', confirmed_on: '2026-09-28', status: 'confirmed',
          signal_status: 'confirmed', price_trigger: 8.91, price_invalidate: 8.91,
          strength: 0.6, grade: 'normal', evidence: { zs_uid: 'ZS-00006' },
        },
        {
          event_id: 'SIG-s1', kind: 'S1', direction: 'bearish',
          observed_on: '2026-10-20', confirmed_on: '2026-10-21', status: 'confirmed',
          signal_status: 'confirmed', price_trigger: 9.5, price_invalidate: 9.9,
          strength: 0.5, grade: 'normal', evidence: {},
        },
      ],
    },
    alerts: {
      as_of: '2026-11-12', is_today: true, summary: '数据日 2026-11-12：2 条提醒',
      notes: [],
      items: [
        {
          alert_id: 'confirmed_buy:SIG-b1', kind: 'confirmed_buy', severity: 'info',
          direction: 'bullish', observed_on: '2026-11-12',
          message: '数据日确认B1（看多），触发价 8.91，失效价 8.91',
          action: '下一交易日开盘按策略执行；先核对失效价与仓位约束。',
        },
        {
          alert_id: 'trailing_stop:2026-11-12', kind: 'trailing_stop', severity: 'critical',
          direction: 'bearish', observed_on: '2026-11-12',
          message: '持仓收盘 8.20 低于移动止损阈值 8.50（峰值 9.24，回撤 8%）',
          action: '下一交易日开盘按策略卖出；若跌停无法成交则顺延。',
        },
      ],
    },
    backtest: {
      status: 'available', errors: [],
      config: { initial_cash: 100000, stop_mode: 'trailing', trail_pct: 0.08 },
      metrics: {
        initial_equity: 100000, final_equity: 101928.87, total_return: 0.019289,
        annual_return: 0.010756, max_drawdown: 0.174926, trade_count: 3,
        win_rate: 0, profit_factor: 0, exposure_ratio: 0.471111,
        avg_holding_days: 60.67,
      },
      equity_curve: [
        { date: '2026-11-11', equity: 101000 },
        { date: '2026-11-12', equity: 101928.87 },
      ],
      trades: [
        {
          security_id: 'SH:600000', status: 'closed', signal_uid: 'SIG-b1',
          signal_type: 'B1', signal_dt: '2026-09-24 00:00:00',
          signal_confirm_dt: '2026-09-28 00:00:00', entry_dt: '2026-09-29 00:00:00',
          entry_price: 8.95, entry_shares: 10000, entry_amount: 89500, entry_fee: 24.0,
          exit_dt: '2026-10-21 00:00:00', exit_price: 9.5, exit_shares: 10000,
          exit_amount: 95000, exit_fee: 70.0, exit_reason: 'S1',
          pnl: 5406.0, return_pct: 0.0603, holding_days: 22, holding_bars: 16,
          mark_price: null, unrealized_pnl: null,
        },
        {
          security_id: 'SH:600000', status: 'open', signal_uid: 'SIG-b2',
          signal_type: 'B1', signal_dt: '2026-10-29 00:00:00',
          signal_confirm_dt: '2026-10-30 00:00:00', entry_dt: '2026-10-31 00:00:00',
          entry_price: 8.9, entry_shares: 11000, entry_amount: 97900, entry_fee: 25.0,
          exit_dt: null, exit_price: null, exit_shares: 0, exit_amount: null,
          exit_fee: null, exit_reason: '', pnl: null, return_pct: 0.002, holding_days: 12,
          holding_bars: 8, mark_price: 8.92, unrealized_pnl: 195.0,
        },
      ],
      open_position: {
        security_id: 'SH:600000', signal_uid: 'SIG-b2', entry_dt: '2026-10-31 00:00:00',
        entry_price: 8.9, entry_shares: 11000, entry_cost: 97925,
        mark_price: 8.92, unrealized_pnl: 195, holding_days: 12,
      },
      benchmark: { total_return: 0.0537, max_drawdown: 0.221 },
      audit: { passed: true, checks: [], issues: [] },
    },
    probability: {
      status: 'available', as_of: '2026-11-12',
      signal: {
        event_id: 'SIG-b1', kind: 'B1', direction: 'bullish',
        observed_on: '2026-09-24', confirmed_on: '2026-09-28',
        price_trigger: 8.91, price_invalidate: 8.91, strength: 0.6, grade: 'normal',
      },
      horizons: {
        '1': horizon(1, 0.6667, 0.25, 0.0833, 12),
        '3': horizon(3, 0.75, 0.25, 0, 12),
        '5': horizon(5, 0.8333, 0.1667, 0, 12),
        '10': horizon(10, 0.75, 0.25, 0, 12),
        '20': horizon(20, 0.5833, 0.4167, 0, 12),
      },
      method: 'confirmed_signal_event_frequency',
      validation_status: 'in_sample_descriptive_not_oos',
      notes: ['条件概率按确认日收盘到 horizon 后收盘的涨跌方向统计。'],
    },
  }
  return { ...base, ...overrides }
}

function horizon(horizonValue: number, up: number, down: number, flat: number, sample: number) {
  return {
    horizon: horizonValue, basis: 'signal_type' as const, status: 'available',
    sample_size: sample, up_probability: up, down_probability: down,
    flat_probability: flat, up_interval_95: [Math.max(0, up - 0.2), Math.min(1, up + 0.2)],
    mean_return: 0.02, median_return: 0.01,
    base: {
      status: 'available', sample_size: 1000, up_probability: 0.5,
      down_probability: 0.48, flat_probability: 0.02, up_interval_95: [0.47, 0.53],
      mean_return: 0, median_return: 0,
    },
    edge: up - 0.5,
  }
}

function mountPanels(value: ChanInsight = insight(), props: Record<string, unknown> = {}) {
  return mount(ChanInsightPanels, {
    props: { insight: value, securityName: '浦发银行', ...props },
    global: { plugins: [ElementPlus], stubs: { LineChart: LineChartStub } },
    attachTo: document.body,
  })
}

describe('chan insight panels', () => {
  it('renders alerts, events, backtest and all probability horizons', () => {
    const wrapper = mountPanels()
    const text = `${wrapper.text()} ${document.body.textContent || ''}`
    expect(text).toContain('今日事件提醒')
    expect(text).toContain('买点确认')
    expect(text).toContain('移动止损')
    expect(text).toContain('B1')
    wrapper.unmount()
  })

  it('shows explicit no-alert state and latest event', () => {
    const value = insight()
    value.alerts = {
      ...value.alerts, items: [], summary: '数据日 2026-11-12 无新事件提醒',
    }
    const wrapper = mountPanels(value)
    const text = wrapper.text()
    expect(text).toContain('无新事件提醒')
    expect(text).toContain('最近事件')
    wrapper.unmount()
  })

  it('shows backtest metrics, trades and audit state', () => {
    const wrapper = mountPanels()
    const text = wrapper.text()
    expect(text).toContain('单股资金回测')
    expect(text).toContain('1.93%')
    expect(text).toContain('未平仓')
    expect(text).toContain('逐笔对账通过')
    wrapper.unmount()
  })

  it('labels profitable trailing exits as 移动止盈 and losing ones as 移动止损', () => {
    const value = insight()
    value.backtest.trades[0] = {
      ...value.backtest.trades[0],
      exit_reason: 'trailing_stop',
      exit_stop_price: 10.12,
      exit_peak_price: 11.0,
      return_pct: 0.154,
    }
    value.backtest.trades[1] = {
      ...value.backtest.trades[1],
      status: 'closed',
      exit_dt: '2026-11-10 00:00:00',
      exit_price: 8.2,
      exit_reason: 'trailing_stop',
      exit_stop_price: 8.4,
      exit_peak_price: 9.1,
      pnl: -1200,
      return_pct: -0.0122,
    }
    const wrapper = mountPanels(value)
    const text = wrapper.text()
    expect(text).toContain('移动止盈')
    expect(text).toContain('移动止损')
    const titles = wrapper.findAll('td[title]').map(cell => cell.attributes('title') || '')
    const profitTitle = titles.find(title => title.includes('移动止盈')) || ''
    expect(profitTitle).toContain('回撤触发')
    expect(profitTitle).toContain('触发阈值')
    expect(profitTitle).toContain('持仓峰值')
    expect(wrapper.text()).toContain('盈利离场显示为“移动止盈”')
    wrapper.unmount()
  })

  it('shows one-day and multi-day probabilities with sample and basis', () => {
    const wrapper = mountPanels()
    const text = wrapper.text()
    expect(text).toContain('后续涨跌概率')
    expect(text).toContain('明日')
    expect(text).toContain('3 日')
    expect(text).toContain('20 日')
    expect(text).toContain('66.67%')
    expect(text).toContain('同类型信号')
    expect(text).toContain('样本 12')
    wrapper.unmount()
  })

  it('states base-rate fallback when no confirmed signal exists', () => {
    const value = insight()
    value.probability = {
      ...value.probability,
      signal: null,
      horizons: {
        '1': {
          ...horizon(1, 0.5, 0.48, 0.02, 1000),
          basis: 'base_rate' as const,
          edge: 0,
        },
      },
    }
    const wrapper = mountPanels(value)
    const text = wrapper.text()
    expect(text).toContain('无最新确认信号')
    expect(text).toContain('全样本基准频率')
    wrapper.unmount()
  })

  it('shows audit failure instead of claiming success', () => {
    const value = insight()
    value.backtest = {
      ...value.backtest,
      audit: {
        passed: false,
        checks: [],
        issues: ['卖出股数与买入股数不一致'],
      },
    }
    const wrapper = mountPanels(value)
    expect(wrapper.text()).toContain('对账未通过')
    expect(wrapper.text()).toContain('卖出股数与买入股数不一致')
    wrapper.unmount()
  })

  it('renders the error state instead of a fake empty table', () => {
    const wrapper = mountPanels(null as unknown as ChanInsight, {
      insight: null, error: '洞察接口暂不可用',
    })
    expect(wrapper.text()).toContain('洞察接口暂不可用')
    wrapper.unmount()
  })
})
