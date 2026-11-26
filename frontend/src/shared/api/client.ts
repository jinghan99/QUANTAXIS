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

async function send<T>(url: string, init: RequestInit, options: RequestOptions): Promise<T> {
  const timeoutMs = options.timeoutMs ?? 15000
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const abort = () => controller.abort()
  options.signal?.addEventListener('abort', abort, { once: true })
  try {
    const response = await fetch(url, {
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
