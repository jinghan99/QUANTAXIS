import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import CollectionLauncher from '../../frontend/src/components/collection/CollectionLauncher.vue'
import { createCollectionTask } from '../../frontend/src/api/collection'

vi.mock('../../frontend/src/api/market', () => ({
  getUniverse: vi.fn(async () => []),
  searchSecurities: vi.fn(async () => ({ securities: [] })),
}))
vi.mock('../../frontend/src/api/collection', () => ({
  createCollectionTask: vi.fn(async () => ({ task_id: 'a'.repeat(32) })),
  runFunnelJob: vi.fn(async () => ({ status: 'completed' })),
}))

describe('collection launcher tabs', () => {
  it('switches from kline form to board/financial job panels', async () => {
    const wrapper = mount(CollectionLauncher, { global: { plugins: [ElementPlus] } })
    expect(wrapper.text()).toContain('开始日期')
    expect(wrapper.text()).toContain('周期')
    expect(wrapper.text()).toContain('全量覆盖')
    const inputs = wrapper.findAll('input[type="radio"]')
    expect(inputs.length).toBeGreaterThanOrEqual(4)
    await inputs[1].setValue(true)
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('采集新浪行业/概念板块定义')
    expect(wrapper.text()).not.toContain('开始日期')
    await inputs[3].setValue(true)
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('采集 TDX 财务报告')
  })

  it('sends scope=all without expanding the collected universe', async () => {
    ;(createCollectionTask as unknown as ReturnType<typeof vi.fn>).mockClear()
    const wrapper = mount(CollectionLauncher, { global: { plugins: [ElementPlus] } })
    const submit = wrapper.findAll('button').find(button => button.text().includes('开始采集'))
    expect(submit).toBeTruthy()
    await submit!.trigger('click')
    await flushPromises()
    expect(createCollectionTask).toHaveBeenCalledTimes(1)
    const body = (createCollectionTask as unknown as ReturnType<typeof vi.fn>)
      .mock.calls[0][0] as Record<string, unknown>
    expect(body.scope).toBe('all')
    expect(body).not.toHaveProperty('securities')
  })
})
