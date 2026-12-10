import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import AgentSettingsView from '../../frontend/src/views/system/AgentSettingsView.vue'

vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))

const { saveSettings } = vi.hoisted(() => ({
  saveSettings: vi.fn(async (payload: unknown) => ({
    status: 'available',
    settings: {
      environment: 'dev',
      active: (payload as { active?: string }).active || 'deepseek',
      config_version: 2, updated_at: null, updated_by: null, providers: {},
    },
  })),
}))

vi.mock('../../frontend/src/api/agent', async importOriginal => {
  const actual = await importOriginal<typeof import('../../frontend/src/api/agent')>()
  return {
    ...actual,
    getAgentSettings: vi.fn(async () => ({
      status: 'available',
      settings: {
        environment: 'dev', active: 'deepseek', config_version: 1,
        updated_at: '2026-12-04T10:00:00+00:00', updated_by: 'web_ui',
        providers: {
          deepseek: {
            label: 'DeepSeek', type: 'openai_compatible',
            base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat',
            temperature: 0, max_steps: 6, timeout_s: 60,
            has_key: true, key_hint: 'sk-1****cdef',
          },
        },
      },
      options: {
        types: [
          { value: 'openai_compatible', label: 'OpenAI 兼容' },
          { value: 'ollama', label: 'Ollama 本地' },
        ],
        defaults: { temperature: 0, max_steps: 6, timeout_s: 60, ollama_base_url: 'http://127.0.0.1:11434/v1' },
      },
    })),
    getAgentHealth: vi.fn(async () => ({
      status: 'available', engine: 'ready', provider_id: 'deepseek',
      label: 'DeepSeek', model: 'deepseek-chat', config_version: 1, error: null,
    })),
    saveAgentSettings: saveSettings,
    testAgentSettings: vi.fn(async () => ({ status: 'available', latency_ms: 120, model: 'deepseek-chat' })),
  }
})

async function mountView() {
  const wrapper = mount(AgentSettingsView, { global: { plugins: [ElementPlus] } })
  await flushPromises()
  return wrapper
}

describe('AgentSettingsView', () => {
  beforeEach(() => {
    saveSettings.mockClear()
  })

  it('shows provider, masked key hint and plaintext-storage warning', async () => {
    const wrapper = await mountView()
    const text = wrapper.text()
    expect(text).toContain('DeepSeek')
    expect(text).toContain('sk-1****cdef')
    expect(text).toContain('密钥明文存储于共享 MongoDB')
    expect(text).toContain('配置版本 1')
    expect(wrapper.html()).not.toContain('sk-1234567890abcdef')
  })

  it('saves without resubmitting an unchanged key', async () => {
    const wrapper = await mountView()
    const modelInput = wrapper.find('input[placeholder^="例如 deepseek"]')
    await modelInput.setValue('deepseek-reasoner')
    await flushPromises()
    const saveButton = wrapper.findAll('button').find(button => button.text().includes('保存配置'))
    expect(saveButton).toBeTruthy()
    await saveButton!.trigger('click')
    await flushPromises()
    expect(saveSettings).toHaveBeenCalledTimes(1)
    const payload = saveSettings.mock.calls[0][0] as {
      providers: Record<string, { model: string; api_key?: string }>
    }
    expect(payload.providers.deepseek.model).toBe('deepseek-reasoner')
    expect(payload.providers.deepseek.api_key).toBeUndefined()
  })
})
