/** Human-readable collection task names shared by the cockpit and collection views. */

export interface CollectionTaskLike {
  status?: string
  repair_of?: string | null
  parameters?: {
    period?: string | null
    mode?: string | null
    scope?: 'all' | 'specified' | null
    securities?: string[] | null
  } | null
}

export interface FunnelJobLike {
  kind?: string | null
}

const PERIOD_LABELS: Record<string, string> = {
  day: '日线',
  week: '周线',
  '60min': '60 分钟',
  '30min': '30 分钟',
  '15min': '15 分钟',
  '5min': '5 分钟',
  '1min': '1 分钟',
}

export const FUNNEL_JOB_LABELS: Record<string, string> = {
  board: '板块资金流',
  benchmark: '基准指数',
  financial: '财务数据',
}

const PHASE_LABELS: Record<string, string> = {
  queued: '排队中',
  preflight: '预检',
  download: '下载行情',
  corporate_actions: '除权处理',
  qfq: '复权计算',
  readback: '读回校验',
  saving: '保存',
  finished: '已结束',
  interrupted: '已中断',
  cancelled: '已取消',
  failed: '失败',
}

export function collectionPhaseLabel(phase?: string | null): string {
  if (!phase) return '—'
  return PHASE_LABELS[phase] ?? phase
}

export function collectionPeriodLabel(period?: string | null): string {
  if (!period) return '日线'
  return PERIOD_LABELS[period] ?? period
}

export function collectionScopeLabel(parameters?: CollectionTaskLike['parameters']): string {
  if (parameters?.scope === 'all') return '全部已采集'
  const securities = parameters?.securities
  if (Array.isArray(securities)) {
    if (securities.length === 0) return '指定证券'
    // Scheduled jobs submit the collected universe as an explicit list (about
    // 5,500 identities). Treat such a list as a whole-market task instead of
    // rendering an unreadable "5581 只证券" name.
    if (securities.length >= 1000) return '全市场'
    return securities.length === 1 ? '单只证券' : `${securities.length} 只证券`
  }
  return '全市场'
}

export function collectionModeLabel(mode?: string | null): string {
  if (mode === 'full') return '全量覆盖'
  if (mode === 'incremental') return '增量更新'
  return ''
}

export function collectionTaskName(task: CollectionTaskLike): string {
  const parameters = task.parameters ?? {}
  const parts = [
    `${collectionPeriodLabel(parameters.period)}采集`,
    collectionScopeLabel(parameters),
  ]
  const mode = collectionModeLabel(parameters.mode)
  if (mode) parts.push(mode)
  const name = parts.join(' · ')
  return task.repair_of ? `自动修复 · ${name}` : name
}

export function funnelJobName(job: FunnelJobLike): string {
  const kind = job.kind ?? ''
  const label = FUNNEL_JOB_LABELS[kind] ?? (kind || '数据')
  return `${label}采集`
}

export function isActiveStatus(status?: string | null): boolean {
  return status === 'running' || status === 'queued'
}
