import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ChanVpaScoreSystemCard from '../../frontend/src/components/strategies/chanvpa/ChanVpaScoreSystemCard.vue'
import type { ChanVpaScoreSystem } from '../../frontend/src/api/strategies/chanvpa'

function part(score: number, max: number, status = 'available') {
  return { score, max, status }
}

function payload(overrides: Partial<ChanVpaScoreSystem> = {}): ChanVpaScoreSystem {
  const base: ChanVpaScoreSystem = {
    version: 'chanvpa_score_system_v2',
    hash: 'abc123',
    as_of: '2026-11-20',
    status: 'partial',
    composite: 63.2,
    modules: {
      chan: {
        score: 80, max: 100, completeness: 1, status: 'completed', band: '结构良好',
        parts: {
          structure_level: part(15, 15), bi_zs: part(25, 25),
          divergence: part(0, 20), buy_type: part(30, 30), risk: part(10, 10),
        },
        buy_status: 'confirmed', buy_type: 'B2',
      },
      vpa: {
        score: 60, max: 100, completeness: 1, status: 'completed',
        band: '供应衰竭但需求未接管',
        parts: {},
        supply: {
          score: 80, max: 100, completeness: 1, status: 'completed', band: '供应衰竭',
          parts: {
            volume_decay: part(30, 30), range_contraction: part(20, 25),
            efficiency_decay: part(20, 25), support_test: part(10, 20),
          },
        },
        demand: {
          score: 40, max: 100, completeness: 1, status: 'completed', band: '需求较弱',
          parts: {
            volume_expansion: part(10, 30), price_performance: part(10, 25),
            close_strength: part(10, 20), breakout: part(10, 25),
          },
        },
      },
      trend: {
        score: 55, max: 100, completeness: 1, status: 'completed', band: '趋势修复',
        parts: {
          ma_structure: part(15, 25), slope: part(15, 25),
          momentum: part(10, 20), swing_structure: part(15, 30),
        },
      },
    },
    advice: {
      level: 'supply_watch', tone: 'caution', label: '供应衰竭观察',
      action: '卖压减弱但需求未接管；等待需求确认，不以缩量抄底',
      composite: 63.2, composite_band: '中性',
      summary: 'Chan 80.0 · Supply 80.0 · Demand 40.0 · Trend 55.0',
      notes: [],
    },
    gates: {
      decision: 'supply_watch', label: '供应衰竭观察', phase: 3,
      phase_label: '供应衰竭', reasons: [], unmet: ['需求未进入（Demand < 阈值）'],
    },
    reasons: {
      positive: ['Supply 80.0（供应衰竭）', '买点 B2（confirmed）'],
      negative: ['需求未进入（Demand < 阈值）'],
    },
    credibility: { level: 'medium', completeness: 1, notes: [] },
    buy: { type: 'B2', status: 'confirmed' },
    data_gaps: [],
  }
  return { ...base, ...overrides }
}

function mountCard(score: ChanVpaScoreSystem | null) {
  return mount(ChanVpaScoreSystemCard, {
    props: { score },
    global: { plugins: [ElementPlus] },
    attachTo: document.body,
  })
}

describe('chanvpa score system card', () => {
  it('renders three modules, supply/demand split and gate', () => {
    const wrapper = mountCard(payload())
    const text = wrapper.text()
    expect(text).toContain('缠论结构')
    expect(text).toContain('VPA 供需')
    expect(text).toContain('趋势确认')
    expect(text).toContain('Supply Exhaustion（50%）')
    expect(text).toContain('Demand Entry（50%）')
    expect(text).toContain('供应衰竭观察')
    expect(text).toContain('需求未进入')
    expect(text).toContain('63.2')
    expect(text).toContain('等待需求确认')
    expect(text).toContain('总分 / 100')
    wrapper.unmount()
  })

  it('shows insufficient state without composite', () => {
    const wrapper = mountCard(payload({ status: 'insufficient', composite: null }))
    const text = wrapper.text()
    expect(text).toContain('不可评估')
    expect(text).toContain('可信度')
    wrapper.unmount()
  })

  it('shows empty state when no score', () => {
    const wrapper = mountCard(null)
    expect(wrapper.text()).toContain('尚未生成三评分')
    wrapper.unmount()
  })
})
