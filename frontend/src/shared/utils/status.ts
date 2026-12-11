/** 状态枚举 → 中文展示。界面只显示中文，原始值放 title 或小号等宽文本。 */
export const STATUS_LABELS: Record<string, string> = {
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  partial: '部分完成',
  degraded: '降级',
  failed: '失败',
  cancelled: '已取消',
  interrupted: '已中断',
  stored: '已存储',
  available: '可用',
  missing: '缺失',
  unsupported: '不支持',
  superseded: '已替代',
  ready: '就绪',
  unavailable: '不可用',
  passed: '校验通过',
  not_run: '未校验',
  // 扫描阶段（phase）与终态复用同一套中文，避免页面出现 finished/scan 原文
  scan: '扫描中',
  persist: '保存中',
  finished: '已完成',
  interrupted_at_startup: '启动中断',
}

export function statusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return STATUS_LABELS[status] ?? status
}

/** 板块口径：数据库标识 → 中文简称（原始值放 title）。 */
const BASIS_LABELS: Record<string, string> = {
  funnel_board_memberships: '板块成员 PIT',
  stock_block: '板块快照',
}

export function boardBasisLabel(basis: string | null | undefined): string {
  if (!basis) return '—'
  return BASIS_LABELS[basis] ?? basis
}
