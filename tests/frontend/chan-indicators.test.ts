import { describe, expect, it } from 'vitest'
import { atr } from '../../frontend/src/components/strategies/chan/chanIndicators'
import type { ChanBar } from '../../frontend/src/api/strategies/chan'

function bar(dt: string, high: number, low: number, close: number): ChanBar {
  return { dt, open: close, high, low, close, vol: 1 }
}

const bars: ChanBar[] = [
  bar('2026-01-01', 11, 9, 10),
  bar('2026-01-02', 12, 10, 11),
  bar('2026-01-03', 13, 10, 12),
  bar('2026-01-06', 14, 12, 13),
  bar('2026-01-07', 20, 19, 19.5),
]

describe('ATR 计算', () => {
  it('首个值取 period 个 TR 的均值，之后按 Wilder 平滑', () => {
    // TR: 2, 3, 2, 7（最后一根跳空高开，|高-前收| = 7）
    // ATR(2): (2+3)/2 = 2.5 → (2.5+2)/2 = 2.25 → (2.25+7)/2 = 4.625
    expect(atr(bars, 2)).toEqual([
      { index: 2, value: 2.5 },
      { index: 3, value: 2.25 },
      { index: 4, value: 4.625 },
    ])
  })

  it('不足 period+1 根时不输出，避免虚假起点', () => {
    expect(atr(bars.slice(0, 2), 2)).toEqual([])
    expect(atr(bars.slice(0, 3), 14)).toEqual([])
    expect(atr([], 14)).toEqual([])
  })

  it('默认周期为 14，第一个点落在第 15 根', () => {
    const many = Array.from({ length: 20 }, (_, index) => bar(`2026-02-${String(index + 1).padStart(2, '0')}`, 12, 10, 11))
    const points = atr(many)
    expect(points[0].index).toBe(14)
    expect(points).toHaveLength(6)
    expect(points.every(point => point.value === 2)).toBe(true)
  })
})
