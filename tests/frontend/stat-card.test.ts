import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import StatCard from '../../frontend/src/shared/components/StatCard.vue'

describe('StatCard 字号自适应', () => {
  const mountCard = (value: string, hint?: string) => mount(StatCard, {
    props: { label: '数据日', value, ...(hint ? { hint } : {}) },
    global: { stubs: { AppIcon: true } },
  })

  it('短值使用默认字号', () => {
    const wrapper = mountCard('55')
    const value = wrapper.find('.stat-value')
    expect(value.classes()).not.toContain('is-medium')
    expect(value.classes()).not.toContain('is-long')
  })

  it('日期等 8-10 字符降为中等字号并保留全文', () => {
    const wrapper = mountCard('2026-12-10')
    const value = wrapper.find('.stat-value')
    expect(value.classes()).toContain('is-medium')
    expect(value.text()).toBe('2026-12-10')
    expect(value.attributes('title')).toBe('2026-12-10')
  })

  it('超长值降为小字号并保留全文，不靠省略号', () => {
    const wrapper = mountCard('板块成员 PIT 快照')
    const value = wrapper.find('.stat-value')
    expect(value.classes()).toContain('is-long')
    expect(value.text()).toBe('板块成员 PIT 快照')
  })

  it('hint 也带 title，便于查看完整来源标识', () => {
    const wrapper = mountCard('已完成', 'funnel_board_memberships')
    expect(wrapper.find('.stat-hint').attributes('title')).toBe('funnel_board_memberships')
  })
})
