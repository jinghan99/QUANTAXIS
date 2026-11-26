import { describe, expect, it } from 'vitest'
import { chanExitLabel, chanExitLabels } from '../../frontend/src/shared/utils/chanLabels'

describe('chanExitLabel', () => {
  it('盈利的回撤触发显示为移动止盈', () => {
    expect(chanExitLabel('trailing_stop', 0.154)).toBe('移动止盈')
  })

  it('亏损的回撤触发仍显示为移动止损', () => {
    expect(chanExitLabel('trailing_stop', -0.0342)).toBe('移动止损')
  })

  it('收益率为 0 或缺失时不冒充止盈', () => {
    expect(chanExitLabel('trailing_stop', 0)).toBe('移动止损')
    expect(chanExitLabel('trailing_stop', null)).toBe('移动止损')
    expect(chanExitLabel('trailing_stop')).toBe('移动止损')
  })

  it('其它退出原因不受收益率影响', () => {
    expect(chanExitLabel('S1', 0.2)).toBe('一卖')
    expect(chanExitLabel('invalidation', 0.2)).toBe('背驰失效离场')
    expect(chanExitLabel('profit_take_reduce', 0.2)).toBe('浮盈减仓')
  })

  it('未知原因原样返回，空值显示占位符', () => {
    expect(chanExitLabel('weird_reason', 0.1)).toBe('weird_reason')
    expect(chanExitLabel('', 0.1)).toBe('—')
  })

  it('预留给写入端拆分的原因', () => {
    expect(chanExitLabels.trailing_profit).toBe('移动止盈')
  })
})
