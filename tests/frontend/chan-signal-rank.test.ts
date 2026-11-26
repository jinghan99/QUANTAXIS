import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import SignalRankCard from '../../frontend/src/components/strategies/chan/SignalRankCard.vue'
import type { ChanRank, ChanRankItem } from '../../frontend/src/api/strategies/chan'

const global = { plugins: [ElementPlus] }

function item(overrides: Partial<ChanRankItem>): ChanRankItem {
  return {
    security_id: 'SH600000', name: '浦发银行', board: 'buy', score: 82.5,
    signal_type: 'B2', direction: 'bullish', observed_on: '2026-11-10',
    confirmed_on: '2026-11-11', price_trigger: 10, price_invalidate: 9.5,
    strength: 0.6, grade: 'normal', last_close: 10.2,
    basis: 'full_bucket', status: 'available', sample_size: 120,
    up_probability: 0.62, down_probability: 0.3, flat_probability: 0.08,
    edge: 0.04,
    model: 'B2', trade_side: 'right', grade_v2: 'A', completeness: 0.92,
    risk_reward: 2.4, ret60: 0.12, vs_ma60: 0.05, from_high120: -0.08,
    hard_filter: { passed: true, reasons: [] },
    ...overrides,
  }
}

function rank(items: ChanRankItem[]): ChanRank {
  return {
    status: 'available',
    meta: {
      as_of: '2026-11-14', horizon: 5, window: 10, universe: 300, covered: 290,
      failed: 0, candidates: items.length, corpus_signals: 500, elapsed_ms: 1200,
      cache: 'hit', score_model: 'score_v2', score_version: 'v2.0',
      minute_data: 'available', minute_symbols: 280, notes: [],
    },
    items,
  }
}

describe('SignalRankCard V2', () => {
  it('按质量分展示等级、模型、左右侧与趋势', () => {
    const wrapper = mount(SignalRankCard, {
      props: { rank: rank([item({})]) }, global,
    })
    const text = wrapper.text()
    expect(text).toContain('信号榜（综合评分）')
    expect(text).toContain('A')
    expect(text).toContain('二买·右')
    expect(text).toContain('右侧')
    expect(text).toContain('60日 +12.00%')
    expect(text).toContain('完整度 92%')
    expect(text).toContain('60 分钟 280 只')
  })

  it('仅右侧筛选会隐藏左侧 B1 并同步计数', async () => {
    const left = item({
      security_id: 'SH600519', name: '贵州茅台', model: 'B1', trade_side: 'left',
      grade_v2: 'B', score: 68, signal_type: 'B1',
    })
    const wrapper = mount(SignalRankCard, {
      props: { rank: rank([item({}), left]) }, global,
    })
    expect(wrapper.text()).toContain('贵州茅台')
    const inputs = wrapper.findAll('input[type="radio"]')
    const right = inputs.find(input => (input.element as HTMLInputElement).value === 'right')
    await right!.setValue()
    expect(wrapper.text()).not.toContain('贵州茅台')
    expect(wrapper.text()).toContain('浦发银行')
  })

  it('结构过滤未通过时展示原因', () => {
    const blocked = item({
      grade_v2: 'D', score: 40, board: 'buy',
      hard_filter: { passed: false, reasons: ['回抽重新进入中枢'] },
    })
    const wrapper = mount(SignalRankCard, {
      props: { rank: rank([blocked]) }, global,
    })
    expect(wrapper.text()).toContain('结构过滤')
    expect(wrapper.text()).toContain('回抽重新进入中枢')
  })

  it('warming 时不显示空态文案', () => {
    const warming = rank([])
    warming.status = 'warming'
    warming.meta = { ...warming.meta, cache: 'warming' }
    const wrapper = mount(SignalRankCard, { props: { rank: warming }, global })
    expect(wrapper.text()).not.toContain('最近窗口内没有确认买点')
  })
})
