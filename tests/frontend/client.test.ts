import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, errorMessage, request } from '../../frontend/src/shared/api/client'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('api client', () => {
  it('parses JSON and omits empty query parameters', async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }))
    vi.stubGlobal('fetch', fetchSpy)
    const payload = await request<{ ok: boolean }>('/desk/kline', { security: 'SZ:000001', start: '', end: null })
    expect(payload).toEqual({ ok: true })
    expect(fetchSpy).toHaveBeenCalledWith('/desk/kline?security=SZ%3A000001', expect.objectContaining({ method: 'GET' }))
  })

  it('surfaces the backend error message and status', async () => {
    vi.stubGlobal('fetch', vi.fn(async () =>
      new Response(JSON.stringify({ status: 'unavailable', error: 'No QFQ snapshot' }), { status: 503 })))
    await expect(request('/desk/kline')).rejects.toMatchObject({
      name: 'ApiError', status: 503, message: 'No QFQ snapshot',
    })
  })

  it('falls back to the HTTP status text when the body is empty', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('', { status: 404, statusText: 'Not Found' })))
    await expect(request('/qifi')).rejects.toMatchObject({ status: 404, message: 'HTTP 404 Not Found' })
  })

  it('normalises network failures to status 0', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
    const error = await request('/readiness').catch(cause => cause)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(0)
    // 网络层错误必须转成中文可操作提示（不允许把英文 fetch 错误直接展示给用户）
    expect(errorMessage(error)).toContain('网络请求失败')
  })

  it('maps 503 to an explicit unavailable message', () => {
    expect(errorMessage(new ApiError('service down', 503))).toBe('服务暂不可用：service down')
    expect(errorMessage(new ApiError('missing', 404))).toBe('未找到：missing')
    expect(errorMessage(new Error('boom'))).toBe('boom')
  })
})
