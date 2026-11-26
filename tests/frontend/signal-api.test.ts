import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  getSignalFeed, getSignalSettings, markSignalsRead, refreshSignals, saveSignalSettings,
} from '../../frontend/src/api/signals'

afterEach(() => vi.unstubAllGlobals())

function jsonResponse(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status, headers: { 'Content-Type': 'application/json' },
  })
}

describe('signal feed api', () => {
  it('keeps filters in the query string and defaults to all channels', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({
      items: [], total: 0, unread: 0, summary: { total: 0, unread: 0 }, latest_delivery: null,
    }))
    vi.stubGlobal('fetch', fetchSpy)
    await getSignalFeed({ limit: 8, unread: true, channel: 'chan', severity_min: 'warning' })
    const url = String(fetchSpy.mock.calls[0][0])
    expect(url).toContain('/signals/messages?')
    expect(url).toContain('limit=8')
    expect(url).toContain('unread=1')
    expect(url).toContain('channel=chan')
    expect(url).toContain('severity_min=warning')
    expect(url).toContain('scope=all')
  })

  it('reads settings together with the option catalog', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse({
      status: 'available', environment: 'dev',
      settings: { channels: {}, scopes: {}, severity_min: 'info' },
      options: { channels: {}, scopes: [], severities: [] },
      scope_counts: { position: 0, watchlist: 0, other: null, notes: [] },
    })))
    const payload = await getSignalSettings()
    expect(payload.environment).toBe('dev')
    expect(payload.scope_counts.position).toBe(0)
  })

  it('posts a partial settings payload', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ status: 'saved', settings: {} }))
    vi.stubGlobal('fetch', fetchSpy)
    await saveSignalSettings({ severity_min: 'warning' })
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/signals/settings')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({ severity_min: 'warning' })
  })

  it('requests a manual delivery and can preview without writing', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ status: 'completed', counts: {} }))
    vi.stubGlobal('fetch', fetchSpy)
    await refreshSignals({ trigger: 'manual', dry_run: true, scopes: ['position'] })
    const [url, init] = fetchSpy.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe('/signals/refresh')
    expect(init.method).toBe('POST')
    expect(JSON.parse(String(init.body))).toEqual({
      trigger: 'manual', dry_run: true, scopes: ['position'],
    })
  })

  it('marks messages read by id or in bulk', async () => {
    const fetchSpy = vi.fn(async () => jsonResponse({ status: 'available', updated: 1 }))
    vi.stubGlobal('fetch', fetchSpy)
    await markSignalsRead({ message_ids: ['dev|chan|SH:600018|S2|2026-11-11'] })
    expect(JSON.parse(String((fetchSpy.mock.calls[0][1] as RequestInit).body)))
      .toEqual({ message_ids: ['dev|chan|SH:600018|S2|2026-11-11'] })
    await markSignalsRead({ all: true })
    expect(JSON.parse(String((fetchSpy.mock.calls[1][1] as RequestInit).body))).toEqual({ all: true })
  })

  it('surfaces backend validation errors as ApiError messages', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => jsonResponse(
      { status: 'failed', error: '未知设置字段：foo' }, 400)))
    await expect(saveSignalSettings({ foo: true } as never))
      .rejects.toThrow('未知设置字段：foo')
  })
})
