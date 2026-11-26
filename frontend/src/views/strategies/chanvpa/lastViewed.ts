/** ChanVPA 页面记忆：上次证券与窗口天数（与 VPA 的 lastViewed 同一模式）。 */

export const LAST_SECURITY_KEY = 'chanvpa.lastSecurity'
export const WINDOW_DAYS_KEY = 'chanvpa.windowDays'
export const MIN_WINDOW_DAYS = 250
export const MAX_WINDOW_DAYS = 3650

const IDENTITY = /^(SH|SZ|BJ):\d{6}$/

export function readLastSecurity(): string | null {
  try {
    const raw = localStorage.getItem(LAST_SECURITY_KEY) || ''
    return IDENTITY.test(raw) ? raw : null
  } catch {
    return null
  }
}

export function writeLastSecurity(securityId: string): void {
  if (!IDENTITY.test(securityId)) return
  try {
    localStorage.setItem(LAST_SECURITY_KEY, securityId)
  } catch {
    /* 隐私模式忽略 */
  }
}

export function readWindowDays(): number | null {
  try {
    const raw = localStorage.getItem(WINDOW_DAYS_KEY)
    if (raw === null) return null
    const value = Number(raw)
    if (!Number.isInteger(value) || value < MIN_WINDOW_DAYS || value > MAX_WINDOW_DAYS) {
      return null
    }
    return value
  } catch {
    return null
  }
}

export function writeWindowDays(days: number): void {
  if (!Number.isInteger(days) || days < MIN_WINDOW_DAYS || days > MAX_WINDOW_DAYS) return
  try {
    localStorage.setItem(WINDOW_DAYS_KEY, String(days))
  } catch {
    /* 隐私模式忽略 */
  }
}
