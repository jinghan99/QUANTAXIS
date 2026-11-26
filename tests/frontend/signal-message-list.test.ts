import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import SignalMessageList from '../../frontend/src/shared/components/SignalMessageList.vue'
import type { SignalMessage } from '../../frontend/src/api/signals'

function message(patch: Partial<SignalMessage>): SignalMessage {
  return {
    message_id: 'dev|chan|SH:600018|S2|2026-11-11',
    channel: 'chan',
    channel_label: '缠论信号',
    signal_type: 'S2',
    signal_label: '二卖',
    severity: 'critical',
    direction: 'bearish',
    scope: 'position',
    scope_label: '持仓',
    security_id: 'SH:600018',
    name: '上港集团',
    as_of: '2026-11-13',
    observed_on: '2026-11-10',
    confirmed_on: '2026-11-11',
    signal_date: '2026-11-11',
    title: '缠论二卖 S2 已确认（持仓）',
    summary: '2026-11-11 日线已确认看空，收盘 5.73，触发价 5.85。',
    metrics: { close: 5.73, price_trigger: 5.85, price_invalidate: 5.85 },
    link: '/strategies/chan?security=SH:600018',
    source: {},
    rule_version: 'signal_delivery_v1',
    read_at: null,
    ...patch,
  }
}

function mountList(items: SignalMessage[]) {
  return mount(SignalMessageList, {
    props: { items },
    global: { plugins: [ElementPlus], stubs: { SecurityTag: true } },
  })
}

describe('SignalMessageList', () => {
  it('renders severity, channel, scope and numeric hints for chan messages', () => {
    const wrapper = mountList([message({})])
    const text = wrapper.text()
    expect(text).toContain('缠论信号')
    expect(text).toContain('缠论二卖 S2 已确认（持仓）')
    expect(text).toContain('重要')
    expect(text).toContain('持仓')
    expect(text).toContain('2026-11-11')
    expect(text).toContain('触发 5.85')
    expect(text).toContain('收盘 5.73')
    expect(wrapper.find('.unread-dot').exists()).toBe(true)
  })

  it('labels read messages and renders VPA event kinds in Chinese', () => {
    const wrapper = mountList([message({
      channel: 'vpa', channel_label: 'VPA 量价信号', severity: 'warning',
      scope: 'watchlist', scope_label: '自选', read_at: '2026-11-14T00:00:00+00:00',
      confirmed_on: null, observed_on: '2026-11-09', signal_date: '2026-11-09',
      title: 'VPA 数据日看空量价事件',
      metrics: { attention_score: 21, event_kinds: ['demand_test'], last_close: 28.41 },
    })])
    const text = wrapper.text()
    expect(text).toContain('VPA 量价信号')
    expect(text).toContain('自选')
    expect(text).toContain('需求测试')
    expect(text).toContain('关注度 21.0')
    expect(wrapper.find('.unread-dot').exists()).toBe(false)
    expect(text).toContain('已观察')
  })

  it('shows risk thresholds and emits the selected message', async () => {
    const item = message({
      channel: 'risk', channel_label: '止损止盈', signal_type: 'stop_loss',
      signal_label: '止损提醒', severity: 'critical', title: '持仓跌破计划止损价',
      metrics: { close: 5.3, average_price: 5.66, pnl_pct: -6.36, stop_price: 5.39 },
    })
    const wrapper = mountList([item])
    const text = wrapper.text()
    expect(text).toContain('止损 5.39')
    expect(text).toContain('盈亏 -6.36%')
    const button = wrapper.findAll('button').find(entry => entry.text().includes('查看'))
    expect(button).toBeTruthy()
    await button!.trigger('click')
    expect(wrapper.emitted('open')?.[0]?.[0]).toMatchObject({ message_id: item.message_id })
  })
})
