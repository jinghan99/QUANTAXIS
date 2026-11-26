/** 缠论信号的中文展示映射（策略页与 K 线详情卡片共用）。 */

export const chanSignalLabels: Record<string, string> = {
  B1: '一买', B2: '二买', B3: '三买', S1: '一卖', S2: '二卖', S3: '三卖',
}

export const chanDirectionLabels: Record<string, string> = {
  bullish: '看多', bearish: '看空', up: '看多', down: '看空', neutral: '中性',
}

export const chanStatusLabels: Record<string, string> = {
  confirmed: '已确认', pending: '待确认', observed: '已观察',
  invalidated: '已失效', expired: '已过期', failed: '已失败',
}

export const chanStateLabels: Record<string, string> = {
  available: '可用', degraded: '降级', partial: '部分覆盖',
  unavailable: '不可用', unsupported: '不支持',
}

export const chanGradeLabels: Record<string, string> = {
  strong: '强', normal: '中', weak: '弱',
}

export function chanLabel(dictionary: Record<string, string>, value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  return dictionary[String(value)] ?? String(value)
}


/** 平仓退出原因的中文展示（单股回测/组合回测/模拟盘共用）。 */
export const chanExitLabels: Record<string, string> = {
  trailing_stop: '移动止损',
  // 预留：若将来在写入端把盈利回撤离场拆成独立原因
  trailing_profit: '移动止盈',
  invalidation_stop: '失效价止损',
  invalidation: '背驰失效离场',
  zs_retrace: '结构回落离场',
  zs_retrace_reduce: '结构回落减仓',
  profit_take_reduce: '浮盈减仓',
  stop_loss: '止损',
  signal: '信号离场',
  S1: '一卖', S2: '二卖', S3: '三卖',
}

/**
 * 退出原因 + 平仓收益率 → 展示文案。
 *
 * 回撤触发（``trailing_stop``）在盈利时业务语义是「移动止盈」，
 * 亏损时才是「移动止损」；只改展示，不改变存储原因与任何统计口径。
 */
export function chanExitLabel(reason: string, returnPct?: number | null): string {
  if (reason === 'trailing_stop' && returnPct != null && returnPct > 0) {
    return '移动止盈'
  }
  return chanExitLabels[reason] || reason || '—'
}
