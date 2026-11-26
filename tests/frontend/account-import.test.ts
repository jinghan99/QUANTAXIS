import { describe, expect, it } from 'vitest'
import { parseOpeningPositions } from '../../frontend/src/components/accounts/openingImport'

describe('opening position parser', () => {
  it('parses code, quantity and cost with the mark defaulting to cost', () => {
    const parsed = parseOpeningPositions('SH:601899 200 27.29')
    expect(parsed.error).toBeNull()
    expect(parsed.positions).toEqual([
      { security_id: 'SH:601899', quantity: 200, average_price: '27.29', last_price: '27.29' },
    ])
  })

  it('keeps the fourth column as the market price and ignores blank lines', () => {
    const parsed = parseOpeningPositions('\n# 实盘\nSH:513100 300 2.349 2.230\n\n')
    expect(parsed.error).toBeNull()
    expect(parsed.positions[0]).toEqual({
      security_id: 'SH:513100', quantity: 300, average_price: '2.349', last_price: '2.23',
    })
  })

  it('reports the failing line for bad input', () => {
    expect(parseOpeningPositions('600000 100 10').error).toContain('第 1 行')
    expect(parseOpeningPositions('SH:600000 0 10').error).toContain('数量')
    expect(parseOpeningPositions('SH:600000 100 0').error).toContain('成本价')
    expect(parseOpeningPositions('SH:600000 100 10 -1').error).toContain('现价')
    expect(parseOpeningPositions('SH:600000 100 10\nSH:600000 200 11').error).toContain('重复')
    expect(parseOpeningPositions('   ').error).toContain('至少')
  })
})
