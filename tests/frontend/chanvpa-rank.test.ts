import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ChanVpaRankCard from '../../frontend/src/components/strategies/chanvpa/ChanVpaRankCard.vue'
import type { ChanVpaRank } from '../../frontend/src/api/strategies/chanvpa'

const SecurityTagStub = {
  props: ['securityId', 'name'],
  template: '<span class="security-stub">{{ securityId }} {{ name }}</span>',
}

function payload(overrides: Partial<ChanVpaRank> = {}): ChanVpaRank {
  const base: ChanVpaRank = {
    status: 'available',
    as_of: '2026-11-20',
    generated_at: '2026-11-20T18:00:00',
    elapsed_seconds: 123.4,
    coverage: {
      universe: 2319, excluded: 80, prefiltered: 2280,
      candidates: 120, analyzed: 118, with_signal: 118, failed: 2,
    },
    pooled: { horizon: 5, sample_size: 480, up_probability: 0.48, basis: 'pooled_conditional_frequency' },
    rows: [
      {
        rank: 1, security_id: 'SH:600000', name: '浦发银行',
        composite: 72.5, phase: 3, phase_label: '供应衰竭', decision: 'supply_watch',
        advice: '供应衰竭观察', advice_tone: 'caution',
        confirmed_on: '2026-11-19', observed_on: '2026-11-18',
        score: 88, grade: 'A', executable: true, close: 10.5, stop: 9.8, rr: 3.2,
        pullback_ratio: 0.5, confirm_age_bars: 1,
        up_probability: 0.61, down_probability: 0.3, flat_probability: 0.09,
        basis: 'full_bucket', sample_size: 24, edge: 0.13,
      },
      {
        rank: 2, security_id: 'SH:600030', name: '中信证券',
        composite: 58.0, phase: 2, phase_label: '供应减弱', decision: 'watch',
        advice: '普通观察', advice_tone: 'neutral',
        confirmed_on: '2026-11-14', observed_on: '2026-11-13',
        score: 70, grade: 'B', executable: false, close: 25.4, stop: 24.0, rr: 1.8,
        pullback_ratio: 0.7, confirm_age_bars: 6,
        up_probability: 0.52, down_probability: 0.4, flat_probability: 0.08,
        basis: 'base_rate', sample_size: 480, edge: 0.04,
      },
    ],
    notes: [],
    request: { horizon: 5, window: 10 },
  }
  return { ...base, ...overrides }
}

function mountCard(fetcher: () => Promise<ChanVpaRank>) {
  return mount(ChanVpaRankCard, {
    props: { fetcher, pollMs: 0 },
    global: { plugins: [ElementPlus], stubs: { SecurityTag: SecurityTagStub } },
    attachTo: document.body,
  })
}

describe('chanvpa rank card', () => {
  it('shows warming progress', async () => {
    const wrapper = mountCard(async () => ({
      status: 'warming', as_of: '2026-11-20', phase: 'analyze',
      done: 30, total: 120, progress: 0.25, rows: [],
      request: { horizon: 5, window: 10 },
    }))
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(wrapper.text()).toContain('完整分析 30 / 120')
    expect(wrapper.text()).toContain('首次扫描需数分钟')
    wrapper.unmount()
  })

  it('renders ranked rows, coverage and emits selection', async () => {
    const wrapper = mountCard(async () => payload())
    await new Promise(resolve => setTimeout(resolve, 0))
    const text = wrapper.text()
    expect(text).toContain('沪市 2319 只')
    expect(text).toContain('61.00%')
    expect(text).toContain('同结构桶')
    expect(text).toContain('池基准')
    expect(text).toContain('浦发银行')
    expect(text).toContain('72.5')
    expect(text).toContain('供应衰竭观察')
    const rows = wrapper.findAll('tbody tr')
    expect(rows).toHaveLength(2)
    await rows[0].trigger('click')
    expect(wrapper.emitted('select')?.[0]).toEqual(['SH:600000'])
    wrapper.unmount()
  })

  it('shows explicit error', async () => {
    const wrapper = mountCard(async () => { throw new Error('扫描失败') })
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(wrapper.text()).toContain('扫描失败')
    wrapper.unmount()
  })

  it('shows empty state when no candidates', async () => {
    const wrapper = mountCard(async () => payload({
      rows: [],
      coverage: { universe: 2319, excluded: 80, prefiltered: 2280, candidates: 0, analyzed: 0, with_signal: 0, failed: 0 },
    }))
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(wrapper.text()).toContain('最近窗口内没有确认的 B2')
    wrapper.unmount()
  })
})
