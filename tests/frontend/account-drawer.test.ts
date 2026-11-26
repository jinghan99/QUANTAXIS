import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import AccountDrawer from '../../frontend/src/components/accounts/AccountDrawer.vue'

const detail = {
  account: { account_cookie: 'TEST_ACCOUNT', balance: 10000 },
  cash: 9000,
  positions: [{ security_id: 'SH:600000', quantity: 100, average_price: 10,
    last_price: 10, market_value: 1000, float_profit: 0 }],
  operations: [{ kind: 'deposit', amount: 10000, balance_after: 10000, note: 'seed' }],
}

const legacy: Record<string, unknown> = {
  acchistory: { res: {} },
  monthprofit: { res: { '2026-01': 512.5 } },
  historytrade: {
    res: [{ datetime: '2026-01-02 09:30:00', direction: 'BUY', offset: 'OPEN',
      price: 10.25, volume: 100, commission: 1.5, code: '000001' }],
  },
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('account drawer', () => {
  it('loads desk detail and legacy QIFI endpoints, then renders management tabs', async () => {
    const fetchSpy = vi.fn(async (input: string) => {
      const url = new URL(input, 'http://127.0.0.1')
      if (url.pathname.startsWith('/desk/accounts/')) {
        return new Response(JSON.stringify(detail), { status: 200 })
      }
      const action = url.searchParams.get('action') ?? ''
      return new Response(JSON.stringify(legacy[action] ?? { res: {} }), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchSpy)

    const wrapper = mount(AccountDrawer, {
      props: { modelValue: false, cookie: 'TEST_ACCOUNT', model: 'backtest' },
      global: { plugins: [ElementPlus], stubs: { RouterLink: true } },
      attachTo: document.body,
    })
    await wrapper.setProps({ modelValue: true })
    await flushPromises()
    await flushPromises()

    const urls = fetchSpy.mock.calls.map(([input]) => String(input))
    expect(urls.some(url => url.includes('/desk/accounts/TEST_ACCOUNT'))).toBe(true)
    expect(urls.some(url => url.includes('action=acchistory'))).toBe(true)
    expect(urls.some(url => url.includes('action=historytrade'))).toBe(true)

    const text = document.body.textContent ?? ''
    expect(text).toContain('TEST_ACCOUNT')
    expect(text).toContain('可用现金')
    expect(text).toContain('资金调整')
    expect(text).toContain('持仓管理 (1)')
    expect(text).toContain('成交明细 (1)')

    wrapper.unmount()
  })

  it('reloads the drawer when the account or model changes', async () => {
    const detailFor: Record<string, unknown> = {
      FIRST: {
        account: { account_cookie: 'FIRST', balance: 100737.28 },
        cash: 60928.28,
        positions: [{ security_id: 'SH:600018', name: '上港集团', quantity: 3500,
          average_price: 5.66, last_price: 5.73, market_value: 20055, float_profit: 245 }],
        operations: [],
      },
      SECOND: {
        account: { account_cookie: 'SECOND', balance: 7502.98 },
        cash: 1557.98,
        positions: [{ security_id: 'SH:601899', name: '紫金矿业', quantity: 200,
          average_price: 27.29, last_price: 26.38, market_value: 5276, float_profit: -182 }],
        operations: [{ kind: 'position_import', amount: 7502.98, balance_after: 7502.98, note: '期初导入' }],
      },
    }
    const fetchSpy = vi.fn(async (input: string) => {
      const url = new URL(input, 'http://127.0.0.1')
      if (url.pathname.startsWith('/desk/accounts/')) {
        const cookie = decodeURIComponent(url.pathname.split('/')[3] ?? '')
        return new Response(JSON.stringify(detailFor[cookie] ?? detail), { status: 200 })
      }
      const action = url.searchParams.get('action') ?? ''
      return new Response(JSON.stringify(legacy[action] ?? { res: {} }), { status: 200 })
    })
    vi.stubGlobal('fetch', fetchSpy)

    const wrapper = mount(AccountDrawer, {
      props: { modelValue: false, cookie: 'FIRST', model: 'backtest' },
      global: { plugins: [ElementPlus], stubs: { RouterLink: true } },
      attachTo: document.body,
    })
    await wrapper.setProps({ modelValue: true })
    await flushPromises()
    await flushPromises()
    expect(document.body.textContent).toContain('60,928.28')
    expect(document.body.textContent).toContain('上港集团')

    await wrapper.setProps({ cookie: 'SECOND', model: 'realtime' })
    await flushPromises()
    await flushPromises()
    expect(document.body.textContent).toContain('1,557.98')
    expect(document.body.textContent).toContain('紫金矿业')
    expect(document.body.textContent).not.toContain('60,928.28')
    expect(document.body.textContent).toContain('期初导入')

    const urls = fetchSpy.mock.calls.map(([input]) => String(input))
    expect(urls.some(url => url.includes('/desk/accounts/SECOND?model=realtime'))).toBe(true)

    wrapper.unmount()
  })
})
