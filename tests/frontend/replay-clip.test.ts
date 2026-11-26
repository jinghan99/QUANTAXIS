import { describe, expect, it } from 'vitest'
import { clipByCount, clipSignals } from '../../frontend/src/components/strategies/chan/replayClip'

describe('replay structure clipping', () => {
  it('keeps the prefix up to the confirmed count', () => {
    expect(clipByCount([1, 2, 3, 4], 2)).toEqual([1, 2])
  })

  it('returns empty for zero or negative counts', () => {
    expect(clipByCount([1, 2, 3], 0)).toEqual([])
    expect(clipByCount([1, 2, 3], -5)).toEqual([])
  })

  it('does not exceed the available items', () => {
    expect(clipByCount([1, 2], 99)).toEqual([1, 2])
  })

  it('passes everything through when counts are missing', () => {
    const items = [1, 2, 3]
    expect(clipByCount(items, null)).toBe(items)
    expect(clipByCount(items, undefined)).toBe(items)
  })

  it('filters signals by observation date', () => {
    const signals = [
      { dt: '2026-01-05 00:00:00', uid: 'a' },
      { dt: '2026-03-01 00:00:00', uid: 'b' },
    ]
    expect(clipSignals(signals, '2026-02-01').map((s) => s.uid)).toEqual(['a'])
    expect(clipSignals(signals, null)).toEqual(signals)
  })
})

describe('replay structure clipping by end date', () => {
  it('drops elements whose end date is after the cursor', async () => {
    const { clipByEnd } = await import('../../frontend/src/components/strategies/chan/replayClip')
    const bis = [
      { sdt: '2026-01-01 00:00:00', edt: '2026-01-10 00:00:00' },
      { sdt: '2026-01-10 00:00:00', edt: '2026-02-01 00:00:00' },
    ]
    expect(clipByEnd(bis, '2026-01-15', 'edt')).toHaveLength(1)
    expect(clipByEnd(bis, '2026-03-01', 'edt')).toHaveLength(2)
    expect(clipByEnd(bis, null, 'edt')).toHaveLength(2)
  })
})
