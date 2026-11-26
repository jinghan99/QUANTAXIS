/** Chinese presentation labels shared by strategy event timelines. */

export const directionLabels: Record<string, string> = {
  bullish: '多', bearish: '空', neutral: '中性', up: '上涨', down: '下跌',
}

export const eventStatusLabels: Record<string, string> = {
  observed: '已观察', confirmed: '已确认', failed: '已失败',
  pending: '待确认', expired: '已过期',
}

export const eventKindLabels: Record<string, string> = {
  upper_wick_rejection: '上影线拒绝',
  lower_wick_rejection: '下影线拒绝',
  effort_without_progress: '放量无进展',
  upward_price_volume_confirmation: '上涨量价确认',
  downward_price_volume_confirmation: '下跌量价确认',
  upward_breakout: '向上突破',
  downward_breakout: '向下突破',
  false_breakout_up: '向上伪突破',
  false_breakout_down: '向下伪突破',
  high_volume_long_legged_doji: '高量长腿十字',
  low_volume_long_legged_doji: '低量长腿十字',
  high_body_low_volume_anomaly: '高实体低量异常',
  low_volume_expansion: '低量宽幅异常',
  distribution_warning: '放量滞涨警示',
  absorption_strength: '放量承接',
  shooting_star: '射击十字星',
  hammer: '锤头线',
  hanging_man: '吊人线',
  selling_climax_sequence: '放量止涨序列',
  buying_climax_sequence: '放量止跌序列',
  uptrend_volume_confirmation: '多根上涨量价确认',
  downtrend_volume_confirmation: '多根下跌量价确认',
  uptrend_volume_divergence: '上涨量价背离',
  downtrend_volume_divergence: '下跌量价背离',
  supply_test: '供给测试',
  demand_test: '需求测试',
  failed_supply_test: '供给测试失败',
  failed_demand_test: '需求测试失败',
  stopping_volume_bullish_candidate: '放量止跌候选',
  stopping_volume_bearish_candidate: '放量止涨候选',
  downtrend_climax_candidate: '买入高峰候选',
  uptrend_climax_candidate: '抛售高峰候选',
  probability_edge: '历史概率偏离',
}

export const alertSeverityLabels: Record<string, string> = {
  critical: '重要', warning: '警示', info: '提示',
}

export function label(dictionary: Record<string, string>, value: unknown, fallback = '—'): string {
  if (value === null || value === undefined || value === '') return fallback
  return dictionary[String(value)] ?? String(value)
}

export function alertDetail(alert: object): string {
  const parts: string[] = []
  const record = alert as Record<string, unknown>
  const trigger = record.trigger as Record<string, unknown> | null | undefined
  if (trigger && typeof trigger === 'object') {
    const [key, value] = Object.entries(trigger)[0] ?? []
    if (key && value !== undefined) parts.push(`触发：收盘${key === 'above' ? '高于' : '低于'} ${value}`)
  }
  const invalidation = record.invalidation as Record<string, unknown> | null | undefined
  if (invalidation && typeof invalidation === 'object') {
    const [key, value] = Object.entries(invalidation)[0] ?? []
    if (key && value !== undefined) parts.push(`失效：收盘${key === 'above' ? '高于' : '低于'} ${value}`)
  }
  const probability = record.probability as Record<string, unknown> | null | undefined
  if (probability && probability.up_probability !== undefined) {
    parts.push(`${probability.horizon}日上涨 ${(Number(probability.up_probability) * 100).toFixed(1)}%` +
      ` / 下跌 ${(Number(probability.down_probability) * 100).toFixed(1)}%`)
  }
  return parts.join('；') || '—'
}
