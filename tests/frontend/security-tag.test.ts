import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import SecurityTag from '../../frontend/src/shared/components/SecurityTag.vue'

const RouterLink = {
  props: ['to'],
  template: '<a class="stub-link" :data-path="to.path" :data-query="JSON.stringify(to.query)"><slot /></a>',
}

function mountTag(props: Record<string, unknown>) {
  return mount(SecurityTag, {
    props,
    global: { plugins: [ElementPlus], stubs: { RouterLink } },
    attachTo: document.body,
  })
}

afterEach(() => {
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
})

describe('security tag', () => {
  it('shows the provided name and links to the market detail', () => {
    const wrapper = mountTag({ securityId: 'SH:600000', name: '浦发银行' })
    expect(wrapper.text()).toContain('SH:600000')
    expect(wrapper.text()).toContain('浦发银行')
    const link = wrapper.get('a')
    expect(link.attributes('data-path')).toBe('/market/kline')
    expect(link.attributes('data-query')).toContain('SH:600000')
  })

  it('links to the funnel stock page when target=funnel', () => {
    const wrapper = mountTag({
      securityId: 'SZ:000001', name: '平安银行', target: 'funnel', run: 'r' + 'a'.repeat(31),
    })
    const link = wrapper.get('a')
    expect(link.attributes('data-path')).toBe('/strategies/funnel/stocks/SZ:000001')
    expect(link.attributes('data-query')).toContain('run')
  })

  it('resolves and caches a missing name through the securities API', async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({
      securities: [{ security_id: 'BJ:920001', market: 'BJ', code: '920001', name: '纬达光电' }],
      count: 1,
    }), { status: 200 }))
    vi.stubGlobal('fetch', fetchSpy)
    const wrapper = mountTag({ securityId: 'BJ:920001' })
    await flushPromises()
    expect(wrapper.text()).toContain('纬达光电')
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(String(fetchSpy.mock.calls[0][0])).toContain('/desk/securities')
  })

  it('shows an explicit placeholder when the name is not collected', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      securities: [], count: 0,
    }), { status: 200 })))
    const wrapper = mountTag({ securityId: 'SH:600000' })
    await flushPromises()
    expect(wrapper.text()).toContain('名称未采集')
  })

  it('shows the collected profile popover on hover and caches it', async () => {
    const profile = {
      security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行',
      name_decode_status: 'decoded',
      listing: { source: 'TDX', fetched_at: '2026-11-12T03:30:00+00:00' },
      industry: { board_name: '货币金融服务', as_of_date: '2026-11-12', source: 'sina' },
      quote: { date: '2026-11-11', close: 10.17, change_pct: 0.5, amount: 496375456, source: 'TDX', suspended: false },
      qfq: { first_date: '2020-01-02', last_date: '2026-11-11', anchor_date: '2026-11-06', status: 'completed' },
      notes: [],
    }
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify(profile), { status: 200 }))
    vi.stubGlobal('fetch', fetchSpy)
    const wrapper = mountTag({ securityId: 'SH:600000', name: '浦发银行' })
    const link = wrapper.get('.security-tag')
    await link.trigger('mouseenter')
    await flushPromises()
    const text = document.body.textContent ?? ''
    expect(text).toContain('上海证券交易所')
    expect(text).toContain('货币金融服务')
    expect(text).toContain('10.17')
    expect(text).toContain('2020-01-02')
    expect(String(fetchSpy.mock.calls[0][0])).toContain('/desk/security-profile')
    await link.trigger('mouseenter')
    await flushPromises()
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('renders invalid identities as static text without a link', () => {
    const wrapper = mountTag({ securityId: '000001' })
    expect(wrapper.find('a').exists()).toBe(false)
    expect(wrapper.text()).toContain('000001')
  })
})
