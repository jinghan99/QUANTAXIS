import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ChanScoreCard from '../../frontend/src/components/strategies/chan/ChanScoreCard.vue'
import type { ChanScore } from '../../frontend/src/api/strategies/chan'

const global = { plugins: [ElementPlus] }

function score(overrides: Partial<ChanScore> = {}): ChanScore {
  return {
    status: 'available',
    meta: {
      symbol: 'SH600000', basis: 'bi', as_of: '2026-11-16',
      params_hash: 'abc123', minute_data: 'available',
      trend: { ret20: 0.03, ret60: 0.12, vs_ma60: 0.05, from_high120: -0.08 },
      notes: [],
    },
    primary: {
      model: 'B2', side: 'right', score: 81, grade: 'A', completeness: 0.92,
      risk_reward: 2.4,
      parts: {
        parent: { score: 10, max: 10, status: 'available' },
        impulse: { score: 12, max: 15, status: 'available' },
        pullback: { score: 20, max: 25, status: 'available' },
        confirm: { score: 15, max: 20, status: 'available' },
        multi_timeframe: { score: 10, max: 10, status: 'available' },
        volume: { score: 6, max: 10, status: 'missing' },
        risk_reward: { score: 8, max: 10, status: 'available' },
      },
      hard_filter: { passed: true, reasons: [] },
      signal_type: 'B2', confirmed_on: '2026-11-14', observed_on: '2026-11-12',
      price_trigger: 10.2, price_invalidate: 9.5, strength: 0.6,
    },
    alternatives: [
      { model: 'B1', side: 'left', score: 63, grade: 'C', signal_type: 'B1', confirmed_on: '2026-11-05' },
    ],
    ...overrides,
  }
}

describe('ChanScoreCard', () => {
  it('展示总分、等级、模型、分项与完整度', () => {
    const wrapper = mount(ChanScoreCard, {
      props: { score: score(), security: 'SH600000' }, global,
    })
    const text = wrapper.text()
    expect(text).toContain('质量分（V2.0）')
    expect(text).toContain('81')
    expect(text).toContain('A')
    expect(text).toContain('二买（右侧）')
    expect(text).toContain('右侧')
    expect(text).toContain('回调结构')
    expect(text).toContain('完整度 92%')
    expect(text).toContain('缺数据')
    expect(text).toContain('其他候选')
    expect(text).toContain('60 日 +12.00%')
  })

  it('结构过滤未通过时显示原因', () => {
    const value = score()
    value.primary!.hard_filter = { passed: false, reasons: ['风险收益比 1.2 < 1.5'] }
    const wrapper = mount(ChanScoreCard, { props: { score: value }, global })
    expect(wrapper.text()).toContain('结构过滤')
    expect(wrapper.text()).toContain('风险收益比 1.2 < 1.5')
  })

  it('顶部有「补齐数据」按钮，无目标位不显示“缺数据”', async () => {
    const value = score()
    value.primary!.parts.risk_reward = { score: 0, max: 10, status: 'unavailable' }
    value.primary!.parts.volume = { score: 6, max: 10, status: 'available' }
    const wrapper = mount(ChanScoreCard, { props: { score: value }, global })
    const text = wrapper.text()
    expect(text).toContain('补齐数据')
    expect(text).toContain('无有效目标位')
    expect(text).not.toContain('缺数据')
    await wrapper.find('.score-actions button').trigger('click')
    expect(wrapper.emitted('backfill')).toBeTruthy()
  })

  it('没有候选时显示明确空态', () => {
    const wrapper = mount(ChanScoreCard, {
      props: { score: { status: 'empty', meta: score().meta, primary: null, alternatives: [] } },
      global,
    })
    expect(wrapper.text()).toContain('无法评分')
  })

  it('错误时不伪造分数', () => {
    const wrapper = mount(ChanScoreCard, {
      props: { score: null, error: '/chan/score 503' }, global,
    })
    expect(wrapper.text()).toContain('/chan/score 503')
  })
})
