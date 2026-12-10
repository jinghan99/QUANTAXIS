import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import AgentView from '../../frontend/src/views/agent/AgentView.vue'

const push = vi.fn()

vi.mock('vue-router', () => ({ useRouter: () => ({ push }) }))

vi.mock('../../frontend/src/api/agent', async importOriginal => {
  const actual = await importOriginal<typeof import('../../frontend/src/api/agent')>()
  return {
    ...actual,
    getAgentHealth: vi.fn(async () => ({
      status: 'unavailable', engine: 'ready',
      error: '尚未配置模型提供方，请先在“系统 → AI 模型”中配置', model: undefined,
    })),
    listAgentRuns: vi.fn(async () => ({ status: 'available', items: [] })),
  }
})

describe('AgentView', () => {
  it('guides to model settings when no provider is configured', async () => {
    const wrapper = mount(AgentView, { global: { plugins: [ElementPlus] } })
    await flushPromises()
    expect(wrapper.text()).toContain('尚未配置模型提供方')
    const button = wrapper.findAll('button').find(item => item.text().includes('前往配置模型'))
    expect(button).toBeTruthy()
    await button!.trigger('click')
    expect(push).toHaveBeenCalledWith('/system/agent')
  })
})
