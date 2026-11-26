/** Parse the opening-position textarea used by the account import dialog. */

import type { OpeningPositionInput } from '../../api/accounts'

export interface ParsedOpeningPositions {
  positions: OpeningPositionInput[]
  error: string | null
}

const CODE = /^(SH|SZ|BJ):[0-9]{6}$/

export function parseOpeningPositions(text: string): ParsedOpeningPositions {
  const positions: OpeningPositionInput[] = []
  const seen = new Set<string>()
  const lines = text.split('\n')
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index].trim()
    if (!line || line.startsWith('#')) continue
    const [securityId, quantity, average, last] = line.split(/\s+/)
    if (!CODE.test(securityId ?? '')) {
      return { positions: [], error: `第 ${index + 1} 行：证券代码需为 SH/SZ/BJ:NNNNNN。` }
    }
    if (seen.has(securityId)) {
      return { positions: [], error: `第 ${index + 1} 行：证券 ${securityId} 重复。` }
    }
    const qty = Number(quantity)
    if (!Number.isInteger(qty) || qty <= 0) {
      return { positions: [], error: `第 ${index + 1} 行：数量需为正整数。` }
    }
    const cost = Number(average)
    if (!Number.isFinite(cost) || cost <= 0) {
      return { positions: [], error: `第 ${index + 1} 行：成本价需为正数。` }
    }
    const mark = last === undefined ? cost : Number(last)
    if (!Number.isFinite(mark) || mark <= 0) {
      return { positions: [], error: `第 ${index + 1} 行：现价需为正数。` }
    }
    seen.add(securityId)
    positions.push({
      security_id: securityId,
      quantity: qty,
      average_price: String(cost),
      last_price: String(mark),
    })
  }
  if (!positions.length) {
    return { positions: [], error: '请至少填写一只持仓。' }
  }
  return { positions, error: null }
}
