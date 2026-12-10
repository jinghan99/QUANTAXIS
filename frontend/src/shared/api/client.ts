/** Minimal typed JSON client with explicit HTTP/business error states. */

export class ApiError extends Error {
  readonly status: number
  readonly payload: unknown

  constructor(message: string, status: number, payload: unknown = null) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.payload = payload
  }
}

export interface RequestOptions {
  timeoutMs?: number
  signal?: AbortSignal
}

function queryString(params?: Record<string, string | number | boolean | null | undefined>): string {
  if (!params) return ''
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    search.set(key, String(value))
  }
  const encoded = search.toString()
  return encoded ? `?${encoded}` : ''
}

export async function request<T>(
  path: string,
  params?: Record<string, string | number | boolean | null | undefined>,
  options: RequestOptions = {},
): Promise<T> {
  return send<T>(`${path}${queryString(params)}`, { method: 'GET' }, options)
}

export async function post<T>(path: string, body: unknown, options: RequestOptions = {}): Promise<T> {
  return send<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }, options)
}

export async function remove<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return send<T>(path, { method: 'DELETE' }, options)
}

/**
 * POST + Server-Sent Events。用于长回答的增量展示；错误统一抛 ApiError。
 * 约定事件体为 `data: {json}\n\n`，无法解析的事件会被跳过而不是中断整条流。
 */
export async function streamJson(
  path: string,
  body: unknown,
  onEvent: (event: unknown) => void,
  options: RequestOptions = {},
): Promise<void> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), options.timeoutMs ?? 180000)
  const abort = () => controller.abort()
  options.signal?.addEventListener('abort', abort, { once: true })
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(body),
      cache: 'no-store',
      signal: controller.signal,
    })
    if (!response.ok) {
      const text = await response.text()
      let payload: unknown = null
      try { payload = text ? JSON.parse(text) : null } catch { payload = text }
      const detail = payload && typeof payload === 'object'
        ? (payload as { error?: string }).error
        : null
      throw new ApiError(detail || `HTTP ${response.status} ${response.statusText}`.trim(),
        response.status, payload)
    }
    if (!response.body) throw new ApiError('当前浏览器不支持流式响应', 0, null)
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const chunks = buffer.split('\n\n')
      buffer = chunks.pop() ?? ''
      for (const chunk of chunks) {
        const data = chunk.split('\n')
          .filter(line => line.startsWith('data:'))
          .map(line => line.slice(5).trim())
          .join('\n')
        if (!data) continue
        try { onEvent(JSON.parse(data)) } catch { /* 跳过无法解析的事件 */ }
      }
    }
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('请求超时或被取消', 0, null)
    }
    throw new ApiError(error instanceof Error ? error.message : String(error), 0, null)
  } finally {
    clearTimeout(timer)
    options.signal?.removeEventListener('abort', abort)
  }
}

// 门户可能挂在 /app/<appname>/ 子路径下；API 仍以根路径书写，这里统一补前缀。
const API_BASE = (import.meta.env.BASE_URL || '/').replace(/\/$/, '')

async function send<T>(url: string, init: RequestInit, options: RequestOptions): Promise<T> {
  const target = url.startsWith('/') ? `${API_BASE}${url}` : url
  const timeoutMs = options.timeoutMs ?? 15000
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const abort = () => controller.abort()
  options.signal?.addEventListener('abort', abort, { once: true })
  try {
    const response = await fetch(target, {
      ...init,
      headers: { Accept: 'application/json', ...(init.headers as Record<string, string> | undefined) },
      cache: 'no-store',
      signal: controller.signal,
    })
    const text = await response.text()
    let payload: unknown = null
    if (text) {
      try {
        payload = JSON.parse(text)
      } catch {
        payload = text
      }
    }
    if (!response.ok) {
      const detail = payload && typeof payload === 'object'
        ? (payload as { error?: string }).error
        : null
      throw new ApiError(detail || `HTTP ${response.status} ${response.statusText}`.trim(),
        response.status, payload)
    }
    return payload as T
  } catch (error) {
    if (error instanceof ApiError) throw error
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('请求超时或被取消', 0, null)
    }
    throw new ApiError(error instanceof Error ? error.message : String(error), 0, null)
  } finally {
    clearTimeout(timer)
    options.signal?.removeEventListener('abort', abort)
  }
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 503) return `服务暂不可用：${error.message}`
    if (error.status === 404) return `未找到：${error.message}`
    if (error.status === 0 && /Failed to fetch|NetworkError|fetch failed|Load failed/i.test(error.message)) {
      return '网络请求失败：无法连接后端服务，请确认服务已启动后重试'
    }
    return error.message
  }
  if (error instanceof Error) {
    if (error.name === 'AbortError') return '请求已取消'
    // fetch 在网络层失败时只会给英文 "Failed to fetch"；页面必须显示中文可操作提示
    if (/Failed to fetch|NetworkError|fetch failed|Load failed/i.test(error.message)) {
      return '网络请求失败：无法连接后端服务，请确认服务已启动后重试'
    }
    return error.message
  }
  return String(error)
}
