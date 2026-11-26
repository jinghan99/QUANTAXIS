import { describe, expect, it } from 'vitest'
import {
  latestPotentiallyClosedDateIso, todayIsoShanghai,
} from '../../frontend/src/shared/utils/dates'

describe('latest potentially closed date', () => {
  it('uses yesterday before the 15:00 Shanghai close', () => {
    // 2026-11-06 13:00 Asia/Shanghai
    expect(latestPotentiallyClosedDateIso(new Date('2026-11-06T05:00:00Z')))
      .toBe('2026-11-05')
  })

  it('allows today after the close', () => {
    // 2026-11-06 16:00 Asia/Shanghai
    expect(latestPotentiallyClosedDateIso(new Date('2026-11-06T08:00:00Z')))
      .toBe('2026-11-06')
  })

  it('skips weekends', () => {
    // 2026-11-09 Monday 13:00 Shanghai -> previous Friday
    expect(latestPotentiallyClosedDateIso(new Date('2026-11-09T05:00:00Z')))
      .toBe('2026-11-06')
  })

  it('reports the Shanghai calendar date for intraday requests', () => {
    // 2026-11-06 17:00 UTC = 2026-11-07 01:00 Shanghai
    expect(todayIsoShanghai(new Date('2026-11-06T17:00:00Z'))).toBe('2026-11-07')
  })
})
