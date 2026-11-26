import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import MarketPulse from '../../frontend/src/components/cockpit/MarketPulse.vue'
import type { MarketBreadth } from '../../frontend/src/api/market'

function breadth(overrides: Partial<MarketBreadth> = {}): MarketBreadth {
  return {
    as_of: '2026-11-05',
    previous_date: '2026-11-04',
    latest_collected: { date: '2026-11-05', bars: 5578, ratio: 0.9602 },
    coverage: { stock_list: 5809, bars: 5578, ratio: 0.9602, status: 'complete' },
    fallback_reason: null,
    universe: {
      total: 5578, up: 4867, down: 627, flat: 84,
      limit_up: 93, limit_down: 1, with_previous: 5578, median_change_pct: 2.02,
    },
    distribution: [
      { key: 'limit_down', label: '跌停', count: 1 },
      { key: 'm8', label: '-8%', count: 8 },
      { key: 'm2', label: '-2%', count: 104 },
      { key: 'zero', label: '0', count: 551 },
      { key: 'p2', label: '2%', count: 2050 },
      { key: 'p8', label: '8%', count: 187 },
      { key: 'limit_up', label: '涨停', count: 200 },
    ],
    yesterday_limit_up: { count: 127, sample: 127, average_change_pct: 4.27, up: 101, down: 22 },
    rating: {
      score: 9.7,
      advice: '大盘走势良好，积极参与',
      inputs: { up_ratio: 0.8725, median_change_pct: 2.02, limit_up: 93, limit_down: 1 },
    },
    indices: [
      { key: 'sh', label: '上证', symbol: '000001.SH', available: true, date: '2026-10-23',
        close: 3690.48, change: 32.4, change_pct: 0.89,
        bars: [{ date: '2026-10-22', close: 3658.1 }, { date: '2026-10-23', close: 3690.48 }] },
      { key: 'cyb', label: '创业', symbol: '399006.SZ', available: true, date: '2026-10-23',
        close: 2684.1, change: 107.4, change_pct: 4.16,
        bars: [{ date: '2026-10-22', close: 2576.7 }, { date: '2026-10-23', close: 2684.1 }] },
    ],
    stocks: { items: [], total: 5578, limit: 1, offset: 0, board: 'all', sort: 'change_pct', order: 'desc' },
    unavailable: [],
    methodology: [],
    units: {},
    ...overrides,
  }
}

describe('cockpit market pulse', () => {
  it('renders indices, breadth, limit moves and rating from the market overview payload', () => {
    const wrapper = mount(MarketPulse, { props: { data: breadth() } })
    const text = wrapper.text()

    expect(text).toContain('大盘评级')
    expect(text).toContain('9.7')
    expect(text).toContain('大盘走势良好，积极参与')
    expect(text).toContain('上证')
    expect(text).toContain('3,690.48')
    expect(text).toContain('+0.89%')
    expect(text).toContain('创业')
    expect(text).toContain('+4.16%')
    expect(text).toContain('上涨 4,867')
    expect(text).toContain('平盘 84')
    expect(text).toContain('下跌 627')
    expect(text).toContain('涨停 93')
    expect(text).toContain('跌停 1')
    expect(text).toContain('中位数 +2.02%')
    expect(text).toContain('昨日涨停今日平均')
    expect(text).toContain('+4.27%')
    expect(text).toContain('数据截至 2026-11-05')
    expect(text).toContain('5,578/5,809')
    expect(text).toContain('96.0%')
    expect(text).toContain('完整')
    expect(text).toContain('指数日线（Alpha300 历史 + TDX 增量）最新 2026-10-23')
    expect(text).toContain('末档为后端分桶：涨停档含涨幅 >8% 的个股')
    expect(wrapper.findAll('.bar-column')).toHaveLength(7)
    expect(wrapper.findAll('.spark')).toHaveLength(2)
    expect(wrapper.find('.breadth-bar .seg.up').attributes('style')).toContain('width')
  })

  it('marks missing index series instead of inventing a quote', () => {
    const payload = breadth({
      indices: [{ key: 'bj50', label: '北证50', symbol: '899050.BJ', available: false, bars: [] }],
    })
    const wrapper = mount(MarketPulse, { props: { data: payload } })
    expect(wrapper.text()).toContain('北证50')
    expect(wrapper.text()).toContain('指数数据未采集')
    expect(wrapper.findAll('.spark')).toHaveLength(0)
  })

  it('keeps partial coverage and fallback reason visible', () => {
    const payload = breadth({
      coverage: { stock_list: 5809, bars: 1200, ratio: 0.2066, status: 'partial' },
      fallback_reason: '2026-11-05 仅覆盖 20.7% 股票清单，已回退到最近完整交易日 2026-10-30',
    })
    const wrapper = mount(MarketPulse, { props: { data: payload } })
    const text = wrapper.text()
    expect(text).toContain('20.7%')
    expect(text).toContain('部分')
    expect(text).toContain('已回退到最近完整交易日 2026-10-30')
  })

  it('renders nothing without an overview payload', () => {
    const wrapper = mount(MarketPulse, { props: { data: null } })
    expect(wrapper.find('.pulse').exists()).toBe(false)
  })
})
