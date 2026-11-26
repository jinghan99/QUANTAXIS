/** 最近访问的证券（跨策略共用，localStorage 持久化）。 */

export interface RecentSecurity {
  securityId: string
  name: string
  at: number
}

export const RECENT_KEY = 'qa.recentSecurities'
export const RECENT_LIMIT = 10

function safeParse(raw: string | null): RecentSecurity[] {
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item): item is RecentSecurity =>
      item && typeof item.securityId === 'string' && /^(SH|SZ|BJ)\d{6}$/.test(item.securityId))
  } catch {
    return []
  }
}

function read(): RecentSecurity[] {
  try {
    return safeParse(localStorage.getItem(RECENT_KEY))
  } catch {
    return []
  }
}

function write(items: RecentSecurity[]): void {
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(items.slice(0, RECENT_LIMIT)))
  } catch {
    /* 隐私模式/配额不足：内存态即可，不影响页面 */
  }
}

/** 最近访问列表（最新在前）。 */
export function listRecent(): RecentSecurity[] {
  return read()
}

/** 记录一次访问：去重、置顶、截断。 */
export function rememberRecent(securityId: string, name = ''): RecentSecurity[] {
  const id = (securityId || '').trim().toUpperCase().replace(':', '')
  if (!/^(SH|SZ|BJ)\d{6}$/.test(id)) return read()
  const others = read().filter(item => item.securityId !== id)
  const next = [{ securityId: id, name: (name || '').trim(), at: Date.now() }, ...others]
    .slice(0, RECENT_LIMIT)
  write(next)
  return next
}

export function clearRecent(): void {
  write([])
}
