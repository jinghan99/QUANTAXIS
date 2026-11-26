import { describe, expect, it } from 'vitest'
import {
  collectionModeLabel,
  collectionPeriodLabel,
  collectionPhaseLabel,
  collectionScopeLabel,
  collectionTaskName,
  funnelJobName,
  isActiveStatus,
} from '../../frontend/src/shared/utils/collection'

describe('collection task names', () => {
  const base = {
    parameters: {
      period: 'day',
      mode: 'incremental',
      securities: null,
      scope: undefined,
    },
  }

  it('names a full-market incremental daily task', () => {
    expect(collectionTaskName(base)).toBe('日线采集 · 全市场 · 增量更新')
  })

  it('treats the scheduled collected universe as a whole-market task', () => {
    const securities = Array.from({ length: 5581 }, (_, index) => `SZ:${String(index).padStart(6, '0')}`)
    expect(collectionTaskName({
      parameters: { period: 'day', mode: 'incremental', securities },
    })).toBe('日线采集 · 全市场 · 增量更新')
  })

  it('names scope=all and full overwrite tasks', () => {
    expect(collectionTaskName({
      parameters: { period: '60min', mode: 'full', scope: 'all', securities: null },
    })).toBe('60 分钟采集 · 全部已采集 · 全量覆盖')
  })

  it('names repair tasks with an explicit prefix and count', () => {
    expect(collectionTaskName({
      repair_of: 'a'.repeat(32),
      parameters: { period: 'day', mode: 'full', securities: ['SZ:000001', 'SH:600000'] },
    })).toBe('自动修复 · 日线采集 · 2 只证券 · 全量覆盖')
  })

  it('distinguishes a single specified security', () => {
    expect(collectionTaskName({
      parameters: { period: 'week', mode: 'incremental', securities: ['SZ:000001'] },
    })).toBe('周线采集 · 单只证券 · 增量更新')
  })

  it('falls back safely when optional fields are missing', () => {
    expect(collectionTaskName({})).toBe('日线采集 · 全市场')
    expect(collectionPeriodLabel(undefined)).toBe('日线')
    expect(collectionPeriodLabel('120min')).toBe('120min')
    expect(collectionModeLabel(undefined)).toBe('')
    expect(collectionScopeLabel(undefined)).toBe('全市场')
  })
})

describe('funnel job names', () => {
  it('maps known funnel kinds and keeps unknown ones visible', () => {
    expect(funnelJobName({ kind: 'board' })).toBe('板块资金流采集')
    expect(funnelJobName({ kind: 'benchmark' })).toBe('基准指数采集')
    expect(funnelJobName({ kind: 'financial' })).toBe('财务数据采集')
    expect(funnelJobName({ kind: 'custom' })).toBe('custom采集')
    expect(funnelJobName({ kind: null })).toBe('数据采集')
  })
})

describe('active statuses', () => {
  it('treats queued and running as active', () => {
    expect(isActiveStatus('running')).toBe(true)
    expect(isActiveStatus('queued')).toBe(true)
    expect(isActiveStatus('completed')).toBe(false)
    expect(isActiveStatus(undefined)).toBe(false)
  })
})

describe('collection phase labels', () => {
  it('maps backend phases to Chinese and keeps unknown phases visible', () => {
    expect(collectionPhaseLabel('download')).toBe('下载行情')
    expect(collectionPhaseLabel('readback')).toBe('读回校验')
    expect(collectionPhaseLabel('finished')).toBe('已结束')
    expect(collectionPhaseLabel('interrupted')).toBe('已中断')
    expect(collectionPhaseLabel('custom-phase')).toBe('custom-phase')
    expect(collectionPhaseLabel(null)).toBe('—')
  })
})
