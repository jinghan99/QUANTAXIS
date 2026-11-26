import { beforeEach, describe, expect, it } from 'vitest'
import {
  LAST_SECURITY_KEY, readLastSecurity, writeLastSecurity,
} from '../../frontend/src/views/strategies/vpa/lastViewed'

describe('vpa last security memory', () => {
  beforeEach(() => localStorage.clear())

  it('round-trips a valid identity', () => {
    writeLastSecurity('SZ:000001')
    expect(readLastSecurity()).toBe('SZ:000001')
    expect(localStorage.getItem(LAST_SECURITY_KEY)).toBe('SZ:000001')
  })

  it('ignores malformed or bare codes', () => {
    writeLastSecurity('000001')
    writeLastSecurity('SH:60000')
    writeLastSecurity('US:AAPL')
    expect(readLastSecurity()).toBeNull()
  })

  it('returns null when the stored value is invalid', () => {
    localStorage.setItem(LAST_SECURITY_KEY, 'not-a-security')
    expect(readLastSecurity()).toBeNull()
  })
})
