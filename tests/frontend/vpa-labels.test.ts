import { describe, expect, it } from 'vitest'
import {
  alertDetail, alertSeverityLabels, alignmentLabels, biasLabels, directionLabels,
  eventKindLabels, evidenceGradeLabels, featureLabels, forecastBasisLabels, label,
  operatorLabel, patternLabels, reasonLabels,
  scenarioDetail, scenarioStatusLabels, stageLabels, strengthLabels, validationLabels,
} from '../../frontend/src/views/strategies/vpa/labels'

describe('vpa presentation labels', () => {
  it('translates backend enumerations without hiding unknown values', () => {
    expect(label(biasLabels, 'undetermined')).toBe('未定')
    expect(label(stageLabels, 'markup')).toBe('上涨推进')
    expect(label(strengthLabels, 'limited')).toBe('有限')
    expect(label(validationLabels, 'not_market_validated')).toBe('未做市场验证')
    expect(label(directionLabels, 'bullish')).toBe('多')
    expect(label(eventKindLabels, 'upper_wick_rejection')).toBe('上影线拒绝')
    expect(label(featureLabels, 'relative_volume')).toBe('量比')
    expect(label(scenarioStatusLabels, 'conditional')).toBe('有条件')
    expect(label(reasonLabels, 'previously_confirmed_zone_missing')).toBe('缺少此前确认的区间')
    expect(label(eventKindLabels, 'failed_supply_test')).toBe('供给测试失败')
    expect(label(eventKindLabels, 'selling_climax_sequence')).toBe('放量止涨序列')
    expect(label(patternLabels, 'triple_bottom')).toBe('三重底候选')
    expect(label(alertSeverityLabels, 'critical')).toBe('重要')
    expect(label(evidenceGradeLabels, 'marginal')).toBe('边际')
    expect(label(alignmentLabels, 'conflict')).toBe('日/周冲突')
    expect(label(forecastBasisLabels, 'event_kind')).toBe('同类事件')
    expect(label(forecastBasisLabels, 'regularized_book_features')).toBe('书中特征正则化模型')
    expect(label(biasLabels, 'new_value')).toBe('new_value')
    expect(label(biasLabels, null)).toBe('—')
  })

  it('formats alert trigger, invalidation and research probability', () => {
    const text = alertDetail({
      trigger: { below: 9.5 },
      invalidation: { above: 9.9 },
      probability: { horizon: 5, up_probability: 0.3, down_probability: 0.7 },
    })
    expect(text).toContain('触发：收盘低于 9.5')
    expect(text).toContain('失效：收盘高于 9.9')
    expect(text).toContain('5日上涨 30.0%')
    expect(text).toContain('下跌 70.0%')
  })

  it('formats conditional scenario triggers and invalidation in Chinese', () => {
    const text = scenarioDetail({
      status: 'conditional',
      trigger: { field: 'completed_close', operator: '<', price: 9.5 },
      minimum_relative_volume: 1.5,
      invalidation: { field: 'completed_close', operator: '>', price: 9.9 },
      requires_subsequent_close_confirmation: true,
    })
    expect(text).toContain('触发：收盘低于 9.5')
    expect(text).toContain('最低量比 1.5')
    expect(text).toContain('失效：收盘高于 9.9')
    expect(text).toContain('需要后续收盘确认')
    expect(operatorLabel('<')).toBe('低于')
    expect(operatorLabel('>')).toBe('高于')
  })
})
