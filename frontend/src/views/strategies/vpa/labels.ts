/** Chinese presentation labels for VPA backend enumerations (display only). */

import { label } from '../../../shared/utils/eventLabels'

export {
  alertDetail, alertSeverityLabels, directionLabels, eventKindLabels, eventStatusLabels, label,
} from '../../../shared/utils/eventLabels'

export const biasLabels: Record<string, string> = {
  undetermined: '未定', bullish: '偏多', bearish: '偏空', neutral: '中性',
}

export const stageLabels: Record<string, string> = {
  markup: '上涨推进', markdown: '下跌推进', accumulation: '吸筹',
  distribution: '派发', accumulation_candidate: '吸筹候选', distribution_candidate: '派发候选',
  range: '横盘区间', undetermined: '未定',
}

export const strengthLabels: Record<string, string> = {
  limited: '有限', moderate: '中等', strong: '强', conflicting: '多空冲突', undetermined: '未定',
}

export const validationLabels: Record<string, string> = {
  not_market_validated: '未做市场验证', validated: '已验证',
  partial: '部分验证', failed: '验证失败',
  in_sample_empirical_not_out_of_sample_calibrated: '样本内经验频率，未做样本外校准',
  walk_forward_out_of_sample: '走样本外评估',
  walk_forward_out_of_sample_validated: '存在样本外有效信号',
  no_validated_edge_base_rate: '无样本外优势，按基准概率',
}

export const predictiveStatusLabels: Record<string, string> = {
  validated_out_of_sample: '样本外有效',
  no_validated_edge_base_rate: '无有效优势',
}

export const evidenceGradeLabels: Record<string, string> = {
  strong: '较强', marginal: '边际', none: '无',
}

export const forecastModelLabels: Record<string, string> = {
  base_rate: '无条件基准',
  frequency: '事件频率',
  logistic: '正则化模型',
}

export const patternLabels: Record<string, string> = {
  triple_top: '三重顶候选',
  triple_bottom: '三重底候选',
  ascending_triangle: '上升三角候选',
  descending_triangle: '下降三角候选',
  symmetrical_triangle: '对称三角/三角旗候选',
}

export const patternDirectionLabels: Record<string, string> = {
  bullish: '偏多', bearish: '偏空', neutral: '待突破',
}

export const alignmentLabels: Record<string, string> = {
  aligned_up: '日/周同向向上', aligned_down: '日/周同向向下', conflict: '日/周冲突',
  range: '日/周区间', unknown: '多周期未定',
}

export const forecastBasisLabels: Record<string, string> = {
  event_kind: '同类事件', event_family: '同族事件',
  event_direction: '同向事件', all_directional_events: '全部方向性事件',
  regularized_book_features: '书中特征正则化模型', base_rate: '无条件基准',
}

export const scenarioLabels: Record<string, string> = {
  bullish: '多头情景', bearish: '空头情景', range: '区间情景',
}

export const scenarioStatusLabels: Record<string, string> = {
  unavailable: '不可用', conditional: '有条件', active: '成立',
  confirmed: '已确认', failed: '已失败',
}

export const reasonLabels: Record<string, string> = {
  previously_confirmed_zone_missing: '缺少此前确认的区间',
  separated_support_resistance_missing: '支撑与压力区间未分离',
  insufficient_history: '历史样本不足',
}

export const featureLabels: Record<string, string> = {
  date: '日期', security_id: '证券', open: '开盘', high: '最高', low: '最低',
  close: '收盘', volume: '成交量', amount: '成交额', adj: '复权因子',
  spread: '振幅', body: '实体', previous_close: '昨收', relative_volume: '量比',
  relative_spread: '相对振幅', relative_body: '相对实体', body_fraction: '实体占比',
  upper_wick_fraction: '上影占比', lower_wick_fraction: '下影占比',
  close_location: '收盘位置', atr: 'ATR', single_price_bar: '一字板',
}

export function operatorLabel(value: unknown): string {
  return value === '<' ? '低于' : value === '>' ? '高于' : String(value ?? '')
}

export function scenarioDetail(scenario: Record<string, unknown>): string {
  const parts: string[] = []
  const trigger = scenario.trigger as Record<string, unknown> | undefined
  if (trigger) {
    parts.push(`触发：${trigger.field === 'completed_close' ? '收盘' : String(trigger.field ?? '')}` +
      `${operatorLabel(trigger.operator)} ${trigger.price ?? '—'}`)
  }
  if (scenario.minimum_relative_volume !== undefined) {
    parts.push(`最低量比 ${scenario.minimum_relative_volume}`)
  }
  const invalidation = scenario.invalidation as Record<string, unknown> | undefined
  if (invalidation) {
    parts.push(`失效：收盘${operatorLabel(invalidation.operator)} ${invalidation.price ?? '—'}`)
  }
  if (scenario.reason) parts.push(`原因：${label(reasonLabels, scenario.reason)}`)
  if (scenario.requires_subsequent_close_confirmation) parts.push('需要后续收盘确认')
  if (scenario.zone_provisional) parts.push('区间为单支点/价量分布近似')
  return parts.join('；') || '—'
}


