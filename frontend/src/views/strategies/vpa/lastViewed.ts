/** Per-browser memory for the last VPA security the user actually loaded. */

export const LAST_SECURITY_KEY = 'quantaxis.vpa.lastSecurity'
const IDENTITY = /^(SH|SZ|BJ):\d{6}$/

function storage(): Storage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

export function readLastSecurity(): string | null {
  const store = storage()
  if (!store) return null
  try {
    const value = store.getItem(LAST_SECURITY_KEY)
    return value && IDENTITY.test(value) ? value : null
  } catch {
    return null
  }
}

export function writeLastSecurity(securityId: string): void {
  if (!IDENTITY.test(securityId)) return
  const store = storage()
  if (!store) return
  try {
    store.setItem(LAST_SECURITY_KEY, securityId)
  } catch {
    // Storage can be disabled (private mode); remembering is best-effort only.
  }
}
