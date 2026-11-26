/**
 * 缠论结构叠加的共享绘制工具（纯 TS，不依赖 Vue/图表实例）。
 *
 * `ChanChart`（策略页）与 `KlineChart`（K 线详情/其他策略页）共用同一套
 * 日期吸附与中枢框绘制，避免两处各画一遍导致口径漂移。
 */

/**
 * 把 ``date`` 吸附到 ``bars`` 中最近的一根，**返回原始 bar 时间串**。
 *
 * 返回完整串而不是 ``YYYY-MM-DD``：分钟级主图的 bar 时间是
 * ``2026-09-05 10:30:00``，若只返回日期，`timeOf` 会生成 00:00 的
 * epoch 秒，`timeToCoordinate` 找不到该时间点，中枢框整块消失。
 *
 * ``edge`` 决定同一天有多根 bar 时取哪一根：
 * - ``start``：取该日**第一根**（用于中枢起点、笔起点）；
 * - ``end``：取该日**最后一根**（用于中枢终点、笔终点）。
 * 跨日时：``start`` 取首个不早于该日的 bar，``end`` 取最后一个不晚于该日的 bar。
 */
export function snapToBar(
  date: string, bars: string[], edge: 'start' | 'end' = 'end',
): string | null {
  if (!date || bars.length === 0) return null
  const day = date.slice(0, 10)
  if (edge === 'start') {
    for (const bar of bars) {
      if (bar.slice(0, 10) >= day) return bar
    }
    return bars[bars.length - 1]
  }
  let prev: string | null = null
  for (const bar of bars) {
    if (bar.slice(0, 10) <= day) prev = bar
    else break
  }
  return prev ?? bars[0]
}

export interface ZoneStyle {
  fill: string
  stroke: string
  dashed?: boolean
  axis?: string
}

export interface ZoneBox {
  left: number
  top: number
  width: number
  height: number
  /** 中枢中轴价格坐标；为空则不画中轴。 */
  zy?: number | null
  style: ZoneStyle
  label?: string
  labelColor?: string
  align?: 'left' | 'right'
}

/** 在已按 DPR 变换过的 2D 上下文里画一个中枢框（含可选中轴与标签）。 */
export function drawZoneBox(ctx: CanvasRenderingContext2D, box: ZoneBox): void {
  const left = Math.min(box.left, box.left + box.width)
  const width = Math.max(Math.abs(box.width), 2)
  const top = Math.min(box.top, box.top + box.height)
  const height = Math.max(Math.abs(box.height), 2)

  ctx.fillStyle = box.style.fill
  ctx.fillRect(left, top, width, height)
  ctx.save()
  if (box.style.dashed) ctx.setLineDash([4, 3])
  ctx.strokeStyle = box.style.stroke
  ctx.lineWidth = 1.2
  ctx.strokeRect(left, top, width, height)
  ctx.restore()

  if (box.style.axis && box.zy != null) {
    ctx.save()
    ctx.setLineDash([2, 4])
    ctx.strokeStyle = box.style.axis
    ctx.beginPath()
    ctx.moveTo(left, box.zy)
    ctx.lineTo(left + width, box.zy)
    ctx.stroke()
    ctx.restore()
  }

  if (box.label) {
    ctx.save()
    ctx.fillStyle = box.labelColor || box.style.stroke
    ctx.font = '11px sans-serif'
    ctx.textAlign = box.align === 'right' ? 'right' : 'left'
    ctx.fillText(box.label, box.align === 'right' ? left + width - 4 : left + 4,
      Math.max(top - 4, 10))
    ctx.restore()
  }
}

/** 中枢框是否与当前可见 bar 窗口有交集（避免把窗口外结构贴到边缘）。 */
export function zoneVisibleInBars(
  sdt: string, edt: string, firstBar: string | undefined, lastBar: string | undefined,
): boolean {
  if (!firstBar || !lastBar) return false
  const start = sdt.slice(0, 10)
  const end = edt.slice(0, 10)
  return end >= firstBar.slice(0, 10) && start <= lastBar.slice(0, 10)
}
