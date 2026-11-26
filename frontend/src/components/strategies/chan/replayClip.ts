/** R3：逐根回放的结构裁剪（纯函数，便于单测）。 */

export interface StructureCounts {
  fx: number
  bi: number
  xd: number
  zs: number
}

/** 按“已确认条数”截取结构数组；``count`` 为空时原样返回。 */
export function clipByCount<T>(items: readonly T[], count: number | null | undefined): T[] {
  if (count === null || count === undefined) return items as T[]
  if (count <= 0) return []
  return (items as T[]).slice(0, Math.min(count, items.length))
}

/** 只保留观察日不晚于游标的信号（回放时不应出现未来信号）。 */
export function clipSignals<T extends { dt: string }>(
  items: readonly T[],
  asOf: string | null | undefined,
): T[] {
  if (!asOf) return items as T[]
  return (items as T[]).filter((item) => (item.dt || '').slice(0, 10) <= asOf)
}

/** 按结束日裁剪结构（笔/线段/中枢用 ``edt``，分型用 ``dt``）。 */
export function clipByEnd<T extends Record<string, unknown>>(
  items: readonly T[],
  asOf: string | null | undefined,
  key: string,
): T[] {
  if (!asOf) return items as T[]
  return (items as T[]).filter((item) => String(item[key] ?? '').slice(0, 10) <= asOf)
}
