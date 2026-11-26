import { beforeEach, describe, expect, it } from 'vitest'
import {
  LAST_SECURITY_KEY, MAX_WINDOW_DAYS, MIN_WINDOW_DAYS, WINDOW_DAYS_KEY,
  readLastSecurity, readWindowDays, writeLastSecurity, writeWindowDays,
} from '../../frontend/src/views/strategies/chanvpa/lastViewed'

describe('chanvpa last viewed memory', () => {
  beforeEach(() => localStorage.clear())

  it('round-trips a valid identity', () => {
    writeLastSecurity('SH:601318')
    expect(readLastSecurity()).toBe('SH:601318')
    expect(localStorage.getItem(LAST_SECURITY_KEY)).toBe('SH:601318')
  })

  it('ignores malformed or bare codes', () => {
    writeLastSecurity('601318')
    writeLastSecurity('SH:60131')
    writeLastSecurity('US:AAPL')
    expect(readLastSecurity()).toBeNull()
    localStorage.setItem(LAST_SECURITY_KEY, 'not-a-security')
    expect(readLastSecurity()).toBeNull()
  })

  it('round-trips a valid window and rejects out-of-range values', () => {
    writeWindowDays(1095)
    expect(readWindowDays()).toBe(1095)
    expect(localStorage.getItem(WINDOW_DAYS_KEY)).toBe('1095')
    writeWindowDays(MIN_WINDOW_DAYS - 1)
    writeWindowDays(MAX_WINDOW_DAYS + 1)
    writeWindowDays(Number.NaN)
    expect(readWindowDays()).toBe(1095)
    localStorage.setItem(WINDOW_DAYS_KEY, 'abc')
    expect(readWindowDays()).toBeNull()
  })
})
