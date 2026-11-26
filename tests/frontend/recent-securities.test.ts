import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import {
  RECENT_KEY, RECENT_LIMIT, clearRecent, listRecent, rememberRecent,
} from '../../frontend/src/shared/utils/recentSecurities'

const store = new Map<string, string>()

beforeEach(() => {
  store.clear()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v) },
      removeItem: (k: string) => { store.delete(k) },
    },
  })
  clearRecent()
})

afterEach(() => {
  store.clear()
})

describe('最近访问证券', () => {
  it('记录后按最新在前返回', () => {
    rememberRecent('SH600000', '浦发银行')
    rememberRecent('SZ000001', '平安银行')
    expect(listRecent().map(i => i.securityId)).toEqual(['SZ000001', 'SH600000'])
  })

  it('重复访问去重并置顶', () => {
    rememberRecent('SH600000', '浦发银行')
    rememberRecent('SZ000001', '平安银行')
    rememberRecent('SH600000', '浦发银行')
    expect(listRecent().map(i => i.securityId)).toEqual(['SH600000', 'SZ000001'])
    expect(listRecent()).toHaveLength(2)
  })

  it('冒号格式归一化为 plain', () => {
    rememberRecent('SH:600000', '浦发银行')
    expect(listRecent()[0].securityId).toBe('SH600000')
  })

  it('非法代码被忽略', () => {
    rememberRecent('600000')
    rememberRecent('HK00700')
    expect(listRecent()).toEqual([])
  })

  it('超过上限截断', () => {
    for (let i = 0; i < RECENT_LIMIT + 5; i += 1) {
      rememberRecent(`SZ${String(100000 + i)}`, `股票${i}`)
    }
    expect(listRecent()).toHaveLength(RECENT_LIMIT)
    expect(listRecent()[0].securityId).toBe(`SZ${String(100000 + RECENT_LIMIT + 4)}`)
  })

  it('损坏的存储不会抛错', () => {
    store.set(RECENT_KEY, 'not-json')
    expect(listRecent()).toEqual([])
  })
})
