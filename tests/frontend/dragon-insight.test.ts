import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import DragonInsightPanels from '../../frontend/src/components/strategies/dragon/DragonInsightPanels.vue'
import type { DragonInsight } from '../../frontend/src/api/strategies/dragon'

const LineChartStub = { template: '<div class="line-stub" />' }

function insight(): DragonInsight {
  return {
    status: 'available',
    strategy_id: 'dragon',
    security_id: 'SH:600000',
    name: '甲',
    board_name: '测试板块',
    as_of: '2026-01-30',
    alerts: {
      as_of: '2026-01-30',
      items: [{
        event_id: 'e1', security_id: 'SH:600000', name: '甲',
        event_date: '2026-01-30', event_type: 'leader_first',
        stage: 'leader', reason: '板块内首个涨停且涨幅第一',
      }],
      note: '数据日 2026-01-30 最近 5 根 K 线内有 1 条事件',
    },
    events: {
      count: 1,
      items: [{
        event_id: 'e1', security_id: 'SH:600000', name: '甲',
        event_date: '2026-01-30', event_type: 'leader_first',
        stage: 'leader', reason: '板块内首个涨停且涨幅第一',
      }],
    },
    backtest: {
      status: 'completed',
      metrics: {
        initial_cash: 100000, final_equity: 101000,
        total_return: 0.01, annualized: 0.02, max_drawdown: -0.03,
        trade_count: 1, win_rate: 1, profit_factor: 2, realized_pnl: 1000,
      },
      trades: [{
        entry_date: '2026-01-05', exit_date: '2026-01-12',
        entry_price: 10, exit_price: 10.1, shares: 1000,
        pnl: 100, return: 0.01, reason: 'sell_signal',
      }],
      equity_curve: [
        { date: '2026-01-30', equity: 100000 },
        { date: '2026-01-31', equity: 101000 },
      ],
      open_position: null,
      audit: { passed: true, issues: [] },
      errors: [],
    },
    probability: {
      as_of: '2026-01-30',
      horizons: {
        '1': {
          horizon: 1, samples: 5, wins: 3, probability: 0.6,
          mean_return: 0.01, interval: { low: 0.2, high: 0.9, method: 'wilson95' },
          basis: 'baseline', degraded: true, basis_fallback: '样本不足，展示全样本基准',
        },
      },
      baseline: {},
      min_condition_samples: 20,
      methodology: [],
    },
    unavailable: [{ field: 'turnover', label: '换手率', reason: '缺少流通股本口径' }],
    methodology: [],
  }
}

describe('DragonInsightPanels', () => {
  it('renders the four fixed panels and degraded probability', () => {
    const wrapper = mount(DragonInsightPanels, {
      props: { insight: insight() },
      global: { plugins: [ElementPlus], stubs: { LineChart: LineChartStub } },
    })
    const text = wrapper.text()
    for (const title of ['今日事件提醒', '事件明细', '单股资金回测', '后续涨跌概率']) {
      expect(text).toContain(title)
    }
    expect(text).toContain('基准降级')
    expect(text).toContain('Wilson 95%')
    expect(text).toContain('龙头首板')
  })
})
