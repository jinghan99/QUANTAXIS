import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  chatWithAgent, getAgentSettings, saveAgentSettings, streamAgent, testAgentSettings,
} from '../../frontend/src/api/agent'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('agent api', () => {
  it('loads settings and health endpoints', async () => {
    const fetchSpy = vi.fn(async (url: string) => new Response(
      JSON.stringify({ status: 'available', settings: { providers: {} } }), { status: 200 }))
    vi.stubGlobal('fetch', fetchSpy)
    await getAgentSettings()
    expect(fetchSpy).toHaveBeenCalledWith('/agent/settings', expect.objectContaining({ method: 'GET' }))
  })

  it('posts settings and test payloads', async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ status: 'available' }), { status: 200 }))
    vi.stubGlobal('fetch', fetchSpy)
    await saveAgentSettings({ active: 'deepseek', providers: {
      deepseek: { type: 'openai_compatible', base_url: 'https://api.deepseek.com/v1',
        model: 'deepseek-chat', temperature: 0, max_steps: 6, timeout_s: 60 },
    } })
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/agent/settings')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toMatchObject({ active: 'deepseek' })

    await testAgentSettings('deepseek')
    const [testUrl, testInit] = fetchSpy.mock.calls[1] as unknown as [string, RequestInit]
    expect(testUrl).toBe('/agent/settings/test')
    expect(JSON.parse(String(testInit.body))).toEqual({ provider_id: 'deepseek' })
  })

  it('posts questions to the chat endpoint', async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ run_id: 'agent_1' }), { status: 200 }))
    vi.stubGlobal('fetch', fetchSpy)
    await chatWithAgent('SH:600000 走势？', { as_of: '2026-12-04' })
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/agent/chat')
    expect(JSON.parse(String(init.body))).toEqual({
      question: 'SH:600000 走势？', as_of: '2026-12-04',
    })
  })

  it('parses SSE events from the stream endpoint', async () => {
    const encoder = new TextEncoder()
    const chunks = [
      'data: {"type":"tool_started","tool":"market.bars"}\n\n',
      'data: {"type":"answer","run_id":"agent_1","answer":"结论"}\n\n',
    ]
    let index = 0
    const body = {
      getReader: () => ({
        read: async () => index < chunks.length
          ? { done: false, value: encoder.encode(chunks[index++]) }
          : { done: true, value: undefined },
      }),
    }
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, body })))
    const events: Array<Record<string, unknown>> = []
    await streamAgent('问题', { onEvent: event => events.push(event as unknown as Record<string, unknown>) })
    expect(events.map(event => event.type)).toEqual(['tool_started', 'answer'])
  })

  it('surfaces stream HTTP failures as ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(
      JSON.stringify({ status: 'unavailable', error: '尚未配置模型' }), { status: 503 })))
    await expect(streamAgent('问题', { onEvent: () => {} }))
      .rejects.toMatchObject({ status: 503, message: '尚未配置模型' })
  })
})
