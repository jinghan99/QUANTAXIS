import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import SecuritySearch from '../../frontend/src/shared/components/SecuritySearch.vue'
import { rememberRecent } from '../../frontend/src/shared/utils/recentSecurities'

const payload = {
  securities: [
    { security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行' },
    { security_id: 'SZ:000001', market: 'SZ', code: '000001', name: '平安银行' },
  ],
  count: 2,
  query: '600',
  limit: 10,
}

function stub(value: unknown = payload, status = 200) {
  return vi.fn(async () => new Response(JSON.stringify(value), { status }))
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('SecuritySearch 共享证券搜索', () => {
  it('按 plain 格式返回代码（默认）', async () => {
    const fetchSpy = stub()
    vi.stubGlobal('fetch', fetchSpy)
    const wrapper = mount(SecuritySearch, {
      props: { modelValue: '' }, global: { plugins: [ElementPlus] },
    })
    const vm = wrapper.vm as unknown as {
      fetchSuggestions: (q: string, cb: (items: unknown[]) => void) => Promise<void>
    }
    const items: Array<Record<string, string>> = []
    await vm.fetchSuggestions('600', list => { items.push(...(list as Array<Record<string, string>>)) })
    await flushPromises()
    expect(fetchSpy).toHaveBeenCalled()
    expect(items.map(i => i.value)).toEqual(['SH600000', 'SZ000001'])
    const url = String((fetchSpy.mock.calls[0] as unknown[])[0])
    expect(url).toContain('/desk/securities')
    expect(url).toContain('query=600')
  })

  it('colon 格式输出 SH:600000（VPA 使用）', async () => {
    vi.stubGlobal('fetch', stub())
    const wrapper = mount(SecuritySearch, {
      props: { modelValue: '', format: 'colon' }, global: { plugins: [ElementPlus] },
    })
    const vm = wrapper.vm as unknown as {
      onSelect: (item: Record<string, unknown>) => void
    }
    vm.onSelect({ value: 'SH600000', label: '浦发银行', securityId: 'SH:600000' })
    await flushPromises()
    expect(wrapper.emitted('update:modelValue')?.at(-1)).toEqual(['SH:600000'])
    expect(wrapper.emitted('select')?.at(-1)).toEqual([{ securityId: 'SH:600000', name: '浦发银行' }])
  })

  it('plain 格式把冒号去掉', async () => {
    vi.stubGlobal('fetch', stub())
    const wrapper = mount(SecuritySearch, {
      props: { modelValue: '' }, global: { plugins: [ElementPlus] },
    })
    const vm = wrapper.vm as unknown as { onSelect: (item: Record<string, unknown>) => void }
    vm.onSelect({ value: 'SH600000', label: '浦发银行', securityId: 'SH:600000' })
    await flushPromises()
    expect(wrapper.emitted('select')?.at(-1)).toEqual([{ securityId: 'SH600000', name: '浦发银行' }])
  })

  it('搜索失败时保留最近访问并告警，不伪装成无匹配', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const store = new Map<string, string>()
    Object.defineProperty(globalThis, 'localStorage', {
      configurable: true,
      value: {
        getItem: (k: string) => store.get(k) ?? null,
        setItem: (k: string, v: string) => { store.set(k, v) },
        removeItem: (k: string) => { store.delete(k) },
      },
    })
    rememberRecent('SH600000', '浦发银行')
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 503 })))
    const wrapper = mount(SecuritySearch, {
      props: { modelValue: '' }, global: { plugins: [ElementPlus] },
    })
    const vm = wrapper.vm as unknown as {
      fetchSuggestions: (q: string, cb: (items: unknown[]) => void) => Promise<void>
    }
    const items: Array<Record<string, unknown>> = []
    await vm.fetchSuggestions('600000', list => { items.push(...(list as Array<Record<string, unknown>>)) })
    await flushPromises()
    expect(items).toHaveLength(1)
    expect(items[0].securityId).toBe('SH600000')
    expect(warn).toHaveBeenCalled()
    warn.mockRestore()
  })

  it('回车抛 enter 事件，值已归一化', async () => {
    vi.stubGlobal('fetch', stub())
    const wrapper = mount(SecuritySearch, {
      props: { modelValue: 'SH:600000' }, global: { plugins: [ElementPlus] },
    })
    const input = wrapper.find('input')
    await input.trigger('keyup.enter')
    await flushPromises()
    expect(wrapper.emitted('enter')?.at(-1)).toEqual(['SH600000'])
  })
})

describe('SecuritySearch 最近访问与查询归一化', () => {
  beforeEach(() => {
    const store = new Map<string, string>()
    Object.defineProperty(globalThis, 'localStorage', {
      configurable: true,
      value: {
        getItem: (k: string) => store.get(k) ?? null,
        setItem: (k: string, v: string) => { store.set(k, v) },
        removeItem: (k: string) => { store.delete(k) },
      },
    })
    rememberRecent('SH600000', '浦发银行')
    rememberRecent('SZ000001', '平安银行')
  })

  it('输入框已有完整代码时，聚焦仍展示全部最近访问', async () => {
    vi.stubGlobal('fetch', stub({ securities: [], count: 0, query: '', limit: 10 }))
    const wrapper = mount(SecuritySearch, {
      props: { modelValue: 'SH:600000', format: 'colon' }, global: { plugins: [ElementPlus] },
    })
    const vm = wrapper.vm as unknown as {
      fetchSuggestions: (q: string, cb: (items: unknown[]) => void) => Promise<void>
    }
    const items: Array<Record<string, unknown>> = []
    await vm.fetchSuggestions('SH:600000', list => { items.push(...(list as Array<Record<string, unknown>>)) })
    await flushPromises()
    expect(items.map(i => i.securityId)).toEqual(['SZ:000001', 'SH:600000'])
    expect(items.every(i => i.recent === true)).toBe(true)
  })

  it('远程查询把 SH:600000 归一成 600000', async () => {
    const fetchSpy = stub({ securities: [], count: 0, query: '600000', limit: 10 })
    vi.stubGlobal('fetch', fetchSpy)
    const wrapper = mount(SecuritySearch, {
      props: { modelValue: '' }, global: { plugins: [ElementPlus] },
    })
    const vm = wrapper.vm as unknown as {
      fetchSuggestions: (q: string, cb: (items: unknown[]) => void) => Promise<void>
    }
    await vm.fetchSuggestions('SH:600000', () => {})
    await flushPromises()
    const url = String((fetchSpy.mock.calls[0] as unknown[])[0])
    expect(url).toContain('query=600000')
    expect(url).not.toContain('SH%3A600000')
  })
})
