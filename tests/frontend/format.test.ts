import { describe, expect, it } from 'vitest'
import {
  changeClass, clampPercent, formatCompact, formatDate, formatDateTime,
  formatDuration, formatNumber, formatPercent, formatPrice, formatRatioPercent,
  formatSigned, toNumber,
} from '../../frontend/src/shared/utils/format'

describe('number formatting', () => {
  it('formats tabular numbers and missing values', () => {
    expect(formatNumber(1234.5, 2)).toBe('1,234.50')
    expect(formatNumber(null)).toBe('—')
    expect(formatNumber('abc')).toBe('—')
    expect(toNumber('12.5')).toBe(12.5)
    expect(formatPrice(10)).toBe('10.00')
  })

  it('uses Chinese units for large amounts', () => {
    expect(formatCompact(1234)).toBe('1,234.00')
    expect(formatCompact(12345)).toBe('1.23 万')
    expect(formatCompact(123456789)).toBe('1.23 亿')
    expect(formatCompact(undefined)).toBe('—')
  })

  it('formats ratios as signed percentages', () => {
    expect(formatPercent(0.0123)).toBe('+1.23%')
    expect(formatPercent(-0.05)).toBe('-5.00%')
    expect(formatPercent(null)).toBe('—')
    expect(formatSigned(0)).toBe('0.00')
    expect(formatSigned(3.2)).toBe('+3.20')
  })

  it('formats unsigned ratios without a plus sign', () => {
    expect(formatRatioPercent(1)).toBe('100.00%')
    expect(formatRatioPercent(0.6567)).toBe('65.67%')
    expect(formatRatioPercent(0)).toBe('0.00%')
    expect(formatRatioPercent(null)).toBe('—')
  })

  it('classifies changes for the A-share palette', () => {
    expect(changeClass(1)).toBe('up')
    expect(changeClass(-1)).toBe('down')
    expect(changeClass(0)).toBe('flat')
    expect(changeClass(null)).toBe('flat')
    expect(clampPercent(130)).toBe(100)
    expect(clampPercent(-1)).toBe(0)
  })
})

describe('date formatting', () => {
  it('normalises ISO datetimes to dates', () => {
    expect(formatDate('2026-11-04T08:10:00+00:00')).toBe('2026-11-04')
    expect(formatDate('2026-11-04')).toBe('2026-11-04')
    expect(formatDate('')).toBe('—')
    expect(formatDate(undefined)).toBe('—')
  })

  it('formats scheduler timestamps with a space separator', () => {
    expect(formatDateTime('2026-11-04 16:10:00+08:00')).toBe('2026-11-04 16:10')
    expect(formatDateTime('2026-11-04T08:10:00')).toContain('2026-11-04')
    expect(formatDateTime('not-a-date')).toBe('not-a-date')
  })

  it('measures task duration defensively', () => {
    expect(formatDuration('2026-11-04T08:00:00', '2026-11-04T08:00:30')).toBe('30s')
    expect(formatDuration('2026-11-04T08:00:00', '2026-11-04T08:02:05')).toBe('2m 5s')
    expect(formatDuration('2026-11-04T08:00:00', '2026-11-04T10:30:00')).toBe('2h 30m')
    expect(formatDuration('2026-11-04T09:00:00', '2026-11-04T08:00:00')).toBe('—')
  })
})
