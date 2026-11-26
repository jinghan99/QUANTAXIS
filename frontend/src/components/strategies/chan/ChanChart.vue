<script setup lang="ts">
/**
 * 缠论主图：K 线 + 笔/线段 + 中枢 + 买卖点，可选叠加更高级别中枢。
 *
 * 叠加层口径
 * ----------
 * 主图是某个级别（如日线），叠加层是**更高级别**的中枢（如周线/月线）。
 * 高级别中枢的起止日期可能不是主图的 bar 日期（周线取该周最后一根日线，
 * 月线取当月最后一根），因此统一用 ``snapToBar`` 吸附到主图最近的 bar，
 * 否则 ``timeToCoordinate`` 返回 null，中枢框会整块消失。
 *
 * 绘制可靠性
 * ----------
 * 中枢框画在独立 canvas 上，坐标来自图表 API，因此**任何**视口变化都要重绘：
 * 时间轴平移/缩放、价格轴缩放、自动缩放、容器 resize、DPR 变化。
 * 实现为每 100ms 检查一次坐标签名（O(1)），签名变化才重绘，
 * 不依赖图库是否提供"价格轴变化"事件。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries,
  createChart, createSeriesMarkers,
  type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type Time,
} from 'lightweight-charts'
import type { ChanBar, ChanBi, ChanFx, ChanSignal, ChanXd, ChanZs, ChanFreq } from '../../../api/strategies/chan'
import { drawZoneBox as paintZoneBox, snapToBar } from '../../../shared/components/chanOverlay'
import { axisModeOf, formatCrosshair, formatTick, type AxisMode } from './chanTimeAxis'
import { atr, macd, movingAverage, volumes } from './chanIndicators'

export interface ChanAccountMarker {
  date: string
  side: 'buy' | 'sell'
  price: number
  quantity: number
  label?: string
}

export interface ChanHoldingLine {
  average_price: number | null
  quantity: number
  label?: string
}

export interface ChanZoneOverlay {
  key: string
  label: string
  color: string
  zs: ChanZs[]
}

const props = withDefaults(defineProps<{
  bars: ChanBar[]
  fx: ChanFx[]
  bi: ChanBi[]
  xd: ChanXd[]
  zs: ChanZs[]
  signals: ChanSignal[]
  height?: number
  showFx?: boolean
  showBi?: boolean
  showXd?: boolean
  showZs?: boolean
  showSignals?: boolean
  /** 主图级别，用于中心标签与 tooltip。 */
  levelLabel?: string
  /** 主图级别：决定时间轴粒度（日/周按日、60 分钟按时分、月按年月）。 */
  freq?: ChanFreq
  /** 更高级别中枢叠加（虚线框）。 */
  overlays?: ChanZoneOverlay[]
  /** 主图均线（MA5/10/20/60）。 */
  showMa?: boolean
  /** 均线周期，默认 MA20/60（来自指标工具箱）。 */
  maPeriods?: number[]
  /** 副图：成交量。 */
  showVol?: boolean
  /** 副图：MACD。 */
  showMacd?: boolean
  /** 副图：ATR(14)。 */
  showAtr?: boolean
  /** 日线用 ``date``；分钟线用 ``datetime``（同日多根不得重叠）。 */
  timeMode?: 'date' | 'datetime'
  /** 账户买入/卖出操作点（价位级标记）。 */
  trades?: ChanAccountMarker[]
  /** 当前持仓成本线（导入持仓没有买入日期时只画这条）。 */
  holding?: ChanHoldingLine | null
  /** 是否显示账户操作叠加（图表上方开关；回放模式由父组件强制关闭）。 */
  showTrades?: boolean
}>(), {
  height: 460,
  showFx: false,
  showBi: true,
  showXd: true,
  showZs: true,
  showSignals: true,
  levelLabel: '',
  freq: 'D',
  overlays: () => [],
  showMa: true,
  maPeriods: () => [20, 60],
  showVol: true,
  showMacd: true,
  showAtr: false,
  timeMode: 'date',
  trades: () => [],
  holding: null,
  showTrades: false,
})

/** 主图高度；副图在此基础上追加，不压缩主图。 */
const MAIN_HEIGHT = 420
const SUB_HEIGHT = 110

const subCount = computed(() => (props.showVol ? 1 : 0) + (props.showMacd ? 1 : 0) + (props.showAtr ? 1 : 0))
const totalHeight = computed(() => (props.height || MAIN_HEIGHT) + subCount.value * SUB_HEIGHT)

const container = ref<HTMLDivElement | null>(null)
const overlay = ref<HTMLCanvasElement | null>(null)
const empty = computed(() => props.bars.length === 0)

let chart: IChartApi | null = null
let candles: ISeriesApi<'Candlestick'> | null = null
let biLine: ISeriesApi<'Line'> | null = null
let xdLine: ISeriesApi<'Line'> | null = null
let markerApi: ISeriesMarkersPluginApi<Time> | null = null
let maSeries: ISeriesApi<'Line'>[] = []
let subSeries: Array<ISeriesApi<'Line'> | ISeriesApi<'Histogram'>> = []
let observer: ResizeObserver | null = null
let rafId = 0
let lastSignature = ''
let lastDrawAt = 0

function token(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function axisMode(): AxisMode {
  return axisModeOf(props.freq)
}

function timeOf(value: string): Time {
  if (props.timeMode !== 'datetime') return value.slice(0, 10) as Time
  const parsed = Date.parse(value.includes('T') ? value : value.replace(' ', 'T'))
  if (!Number.isFinite(parsed)) return value.slice(0, 10) as Time
  return Math.floor(parsed / 1000) as Time
}

function polyline(segments: Array<{ sdt: string; edt: string; start: number; end: number }>) {
  const points: Array<{ time: Time; value: number }> = []
  for (const seg of segments) {
    if (points.length === 0) points.push({ time: timeOf(seg.sdt), value: seg.start })
    points.push({ time: timeOf(seg.edt), value: seg.end })
  }
  return points
}

/** 主图已有的 bar 时间（升序，保留时分秒），用于跨级别吸附。 */
const barDates = computed(() => props.bars.map(b => b.dt))

function xOf(date: string, edge: 'start' | 'end' = 'end'): number | null {
  if (!chart) return null
  const snapped = snapToBar(date, barDates.value, edge)
  if (!snapped) return null
  return chart.timeScale().timeToCoordinate(timeOf(snapped))
}

function drawZoneBox(
  ctx: CanvasRenderingContext2D,
  z: ChanZs,
  style: { fill: string; stroke: string; dashed: boolean; axis?: string },
  label: string,
  labelColor: string,
  align: 'left' | 'right' = 'left',
): void {
  if (!candles) return
  const x1 = xOf(z.sdt, 'start')
  const x2 = xOf(z.edt, 'end')
  const y1 = candles.priceToCoordinate(z.zg)
  const y2 = candles.priceToCoordinate(z.zd)
  if (x1 === null || x2 === null || y1 === null || y2 === null) return
  paintZoneBox(ctx, {
    left: Math.min(x1, x2),
    top: Math.min(y1, y2),
    width: Math.abs(x2 - x1),
    height: Math.abs(y2 - y1),
    zy: style.axis ? candles.priceToCoordinate(z.zz) : null,
    style,
    label,
    labelColor,
    align,
  })
}

function drawZones(): void {
  const canvas = overlay.value
  const host = container.value
  if (!canvas || !host || !chart || !candles) return
  const ratio = window.devicePixelRatio || 1
  const width = host.clientWidth
  const height = host.clientHeight
  if (width <= 0 || height <= 0) return

  // 属性尺寸按 DPR 放大保证清晰；CSS 尺寸由样式固定为 100%，两者不一致会导致
  // 画布被浏览器再次缩放（中枢框整体漂移）。
  const attrW = Math.max(1, Math.floor(width * ratio))
  const attrH = Math.max(1, Math.floor(height * ratio))
  if (canvas.width !== attrW) canvas.width = attrW
  if (canvas.height !== attrH) canvas.height = attrH

  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  ctx.clearRect(0, 0, width, height)

  for (const layer of props.overlays) {
    if (!layer.zs.length) continue
    for (const z of layer.zs) {
      drawZoneBox(
        ctx, z,
        { fill: `${layer.color}0A`, stroke: layer.color, dashed: true },
        `${layer.label}`,
        layer.color,
        'right',
      )
    }
  }

  drawAccountOverlay(ctx, width)
  if (!props.showZs) return
  const stroke = token('--chan-zone', 'rgba(123, 97, 255, 0.75)')
  const fill = token('--chan-zone-fill', 'rgba(123, 97, 255, 0.12)')
  const axis = token('--chan-zone-axis', 'rgba(123, 97, 255, 0.45)')
  for (const z of props.zs) {
    drawZoneBox(
      ctx, z,
      { fill, stroke, dashed: false, axis },
      `L${z.level}`,
      stroke,
    )
  }
}

/** 账户操作（买/卖）与持仓成本线：颜色与买卖点信号区分。 */
const TRADE_COLORS = {
  buy: '#ff2d55',
  sell: '#00e0b8',
  holding: '#b07cf0',
}

function drawAccountOverlay(ctx: CanvasRenderingContext2D, width: number): void {
  if (!props.showTrades || !candles) return
  const avg = props.holding?.average_price
  if (avg != null && avg > 0) {
    const y = candles.priceToCoordinate(avg)
    if (y !== null) {
      ctx.save()
      ctx.strokeStyle = TRADE_COLORS.holding
      ctx.setLineDash([6, 4])
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(0, y)
      ctx.lineTo(width, y)
      ctx.stroke()
      ctx.setLineDash([])
      ctx.fillStyle = TRADE_COLORS.holding
      ctx.font = '11px ui-monospace, SFMono-Regular, Menlo, monospace'
      ctx.fillText(props.holding?.label || `持仓成本 ${avg.toFixed(2)}`, 6, y - 4)
      ctx.restore()
    }
  }
  ctx.font = '11px ui-monospace, SFMono-Regular, Menlo, monospace'
  for (const trade of props.trades) {
    const x = xOf(trade.date, 'end')
    const y = candles.priceToCoordinate(trade.price)
    if (x === null || y === null) continue
    const color = TRADE_COLORS[trade.side]
    ctx.save()
    ctx.strokeStyle = color
    ctx.fillStyle = color
    ctx.lineWidth = 1.5
    // 到价格的短横线，强调“这个价位成交”
    ctx.beginPath()
    ctx.moveTo(x - 8, y)
    ctx.lineTo(x + 8, y)
    ctx.stroke()
    // 菱形标记（与信号圆点、笔线段区分）
    ctx.beginPath()
    ctx.moveTo(x, y - 6)
    ctx.lineTo(x + 6, y)
    ctx.lineTo(x, y + 6)
    ctx.lineTo(x - 6, y)
    ctx.closePath()
    ctx.fill()
    const text = trade.label || `${trade.side === 'buy' ? '买' : '卖'} ${trade.price.toFixed(2)}`
    const above = trade.side === 'sell'
    const textWidth = ctx.measureText(text).width
    // 居中画在标记下方（卖出在上方），加半透明底提升可读性，并夹在画布内
    const textX = Math.min(Math.max(2, x - textWidth / 2), Math.max(2, width - textWidth - 2))
    const textY = above ? y - 10 : y + 16
    ctx.fillStyle = 'rgba(15, 20, 28, 0.82)'
    ctx.fillRect(textX - 2, textY - 10, textWidth + 4, 13)
    ctx.fillStyle = color
    ctx.fillText(text, textX, textY)
    ctx.restore()
  }
}

function viewSignature(): string {
  if (!chart || !candles) return ''
  const host = container.value
  const range = chart.timeScale().getVisibleLogicalRange()
  const anchor = props.bars.length ? candles.priceToCoordinate(props.bars[0].low) : null
  return [
    range ? `${range.from.toFixed(2)}:${range.to.toFixed(2)}` : '-',
    anchor === null ? '-' : anchor.toFixed(1),
    host ? `${host.clientWidth}x${host.clientHeight}` : '-',
    window.devicePixelRatio || 1,
    props.zs.length,
    props.overlays.map(o => `${o.key}:${o.zs.length}`).join(','),
    props.showZs ? 1 : 0,
    props.showTrades
      ? `${props.trades.map(t => `${t.date}:${t.side}:${t.price}`).join(',')}|${props.holding?.average_price ?? '-'}`
      : '', 
  ].join('|')
}

function tick(now: number): void {
  rafId = requestAnimationFrame(tick)
  if (now - lastDrawAt < 100) return
  const sig = viewSignature()
  if (sig === lastSignature) return
  lastSignature = sig
  lastDrawAt = now
  drawZones()
}

function markers(): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = []
  if (props.showFx) {
    for (const fx of props.fx) {
      out.push({
        time: timeOf(fx.dt),
        position: fx.mark === 'G' ? 'aboveBar' : 'belowBar',
        color: fx.grade === 'strong' ? '#f0b429' : '#8b98a5',
        shape: fx.mark === 'G' ? 'arrowDown' : 'arrowUp',
        text: '',
      })
    }
  }
  if (props.showSignals) {
    for (const s of props.signals) {
      out.push({
        time: timeOf(s.dt),
        position: s.direction > 0 ? 'belowBar' : 'aboveBar',
        color: s.direction > 0 ? '#ff7a45' : '#13c2c2',
        shape: 'circle',
        text: s.type,
      })
    }
  }
  return out.sort((a, b) => String(a.time).localeCompare(String(b.time)))
}

const MA_COLORS = ['#5aa9e6', '#f0b429', '#b07cf0', '#4ec9a5']

function rebuildMa(): void {
  if (!chart) return
  for (const series of maSeries) chart.removeSeries(series)
  maSeries = []
  if (!props.showMa) return
  const dates = props.bars.map(b => b.dt)
  const periods = props.showMa ? props.maPeriods : []
  periods.forEach((period, index) => {
    const points = movingAverage(props.bars, period)
    if (!points.length) return
    const series = chart!.addSeries(LineSeries, {
      color: MA_COLORS[index % MA_COLORS.length], lineWidth: 1,
      priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    })
    series.setData(points.map(p => ({ time: timeOf(dates[p.index]), value: p.value })))
    maSeries.push(series)
  })
}

function rebuildSubPanels(): void {
  if (!chart) return
  for (const series of subSeries) chart.removeSeries(series)
  subSeries = []
  const dates = props.bars.map(b => b.dt)
  let pane = 1

  if (props.showVol) {
    const vol = chart.addSeries(HistogramSeries, {
      priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false,
    }, pane)
    vol.setData(volumes(props.bars).map(p => ({
      time: timeOf(dates[p.index]), value: p.value,
      color: props.bars[p.index].close >= props.bars[p.index].open ? '#e05252aa' : '#3aa76daa',
    })))
    subSeries.push(vol)
    pane += 1
  }

  if (props.showMacd) {
    const values = macd(props.bars)
    if (values.hist.length) {
      const hist = chart.addSeries(HistogramSeries, {
        priceLineVisible: false, lastValueVisible: false,
      }, pane)
      hist.setData(values.hist.map(p => ({
        time: timeOf(dates[p.index]),
        value: p.value,
        color: p.value >= 0 ? '#e0525299' : '#3aa76d99',
      })))
      subSeries.push(hist)
      for (const [line, color] of [[values.dif, '#5aa9e6'], [values.dea, '#f0b429']] as const) {
        const series = chart!.addSeries(LineSeries, {
          color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
          crosshairMarkerVisible: false,
        }, pane)
        series.setData(line.map(p => ({ time: timeOf(dates[p.index]), value: p.value })))
        subSeries.push(series)
      }
    }
    pane += 1
  }

  if (props.showAtr) {
    const values = atr(props.bars)
    if (values.length) {
      const series = chart.addSeries(LineSeries, {
        color: '#22d3ee', lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
        crosshairMarkerVisible: false,
      }, pane)
      series.setData(values.map(p => ({ time: timeOf(dates[p.index]), value: p.value })))
      subSeries.push(series)
    }
    pane += 1
  }

  applyPaneRatios()
}

function applyPaneRatios(): void {
  if (!chart) return
  const panes = chart.panes()
  if (panes.length <= 1) return
  panes[0]?.setStretchFactor(MAIN_HEIGHT)
  for (let i = 1; i < panes.length; i += 1) panes[i]?.setStretchFactor(SUB_HEIGHT)
}

function rebuild(): void {
  if (!chart || !candles) return
  candles.setData(props.bars.map(b => ({
    time: timeOf(b.dt), open: b.open, high: b.high, low: b.low, close: b.close,
  })))

  if (biLine) chart.removeSeries(biLine)
  if (xdLine) chart.removeSeries(xdLine)
  biLine = chart.addSeries(LineSeries, { color: '#f0b429', lineWidth: 2, priceLineVisible: false, lastValueVisible: false })
  xdLine = chart.addSeries(LineSeries, { color: '#5aa9e6', lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false })
  biLine.setData(props.showBi ? polyline(props.bi) : [])
  xdLine.setData(props.showXd ? polyline(props.xd) : [])

  if (markerApi) markerApi.setMarkers(markers() as never)
  else markerApi = createSeriesMarkers(candles, markers() as never)

  rebuildMa()
  rebuildSubPanels()
  chart.timeScale().fitContent()
  lastSignature = ''
}

onMounted(() => {
  const host = container.value
  if (!host) return
  chart = createChart(host, {
    height: totalHeight.value,
    layout: {
      background: { type: ColorType.Solid, color: token('--bg-panel', '#111820') },
      textColor: token('--text-muted', '#8b98a5'),
    },
    grid: {
      vertLines: { color: token('--border-subtle', '#1f2933') },
      horzLines: { color: token('--border-subtle', '#1f2933') },
    },
    crosshair: { mode: CrosshairMode.Normal },
    localization: {
      locale: 'zh-CN',
      timeFormatter: (time: Time) => formatCrosshair(time, axisMode()),
    },
    rightPriceScale: { borderColor: token('--border-subtle', '#1f2933') },
    timeScale: {
      borderColor: token('--border-subtle', '#1f2933'),
      rightOffset: 4,
      fixLeftEdge: true,
      timeVisible: props.timeMode === 'datetime',
      secondsVisible: false,
      tickMarkFormatter: (time: Time, tickType: number) =>
        formatTick(time, tickType, axisMode()),
    },
  })
  candles = chart.addSeries(CandlestickSeries, {
    upColor: '#e05252', downColor: '#3aa76d',
    borderUpColor: '#e05252', borderDownColor: '#3aa76d',
    wickUpColor: '#e05252', wickDownColor: '#3aa76d',
  })
  observer = new ResizeObserver(() => { lastSignature = ''; drawZones() })
  observer.observe(host)
  rebuild()
  rafId = requestAnimationFrame(tick)
})

watch(
  () => [props.bars, props.bi, props.xd, props.fx, props.signals, props.zs,
    props.overlays, props.showBi, props.showXd, props.showFx, props.showSignals, props.showZs],
  () => { rebuild(); drawZones() },
  { deep: false },
)

watch(() => [props.freq, props.timeMode], () => {
  chart?.applyOptions({
    localization: {
      locale: 'zh-CN',
      timeFormatter: (time: Time) => formatCrosshair(time, axisMode()),
    },
    timeScale: {
      timeVisible: props.timeMode === 'datetime',
      secondsVisible: false,
      tickMarkFormatter: (time: Time, tickType: number) =>
        formatTick(time, tickType, axisMode()),
    },
  })
  lastSignature = ''
  drawZones()
})

watch(() => [props.height, props.showMa, props.showVol, props.showMacd], () => {
  chart?.applyOptions({ height: totalHeight.value })
  rebuildMa()
  rebuildSubPanels()
  lastSignature = ''
  drawZones()
})

onBeforeUnmount(() => {
  cancelAnimationFrame(rafId)
  observer?.disconnect()
  chart?.remove()
  chart = null
})

defineExpose({ redraw: drawZones })
</script>

<template>
  <div class="chan-chart" :style="{ height: `${totalHeight}px` }">
    <div ref="container" class="chan-chart-host" />
    <canvas ref="overlay" class="chan-chart-overlay" width="1" height="1" />
    <div v-if="levelLabel" class="chan-chart-badge">{{ levelLabel }}</div>
    <div v-if="empty" class="chan-chart-empty">暂无结构数据</div>
  </div>
</template>

<style scoped>
.chan-chart { position: relative; width: 100%; }
.chan-chart-host { position: absolute; inset: 0; }
/* canvas 是替换元素：必须显式给 CSS 尺寸，否则 inset:0 不会拉伸，
   DPR≠1 时会按属性像素显示，导致中枢框整体漂移/放大。
   z-index 必须高于 lightweight-charts 内部 canvas（其值为 1/2），
   否则中枢层会被图表自身画布完全遮住。 */
.chan-chart-overlay {
  position: absolute; inset: 0; width: 100%; height: 100%;
  z-index: 3; pointer-events: none;
}
.chan-chart-badge {
  position: absolute; left: 8px; top: 6px; z-index: 4; pointer-events: none;
  padding: 1px 6px; border-radius: 4px; font-size: 11px;
  color: var(--text-muted, #8b98a5); background: var(--bg-elevated, #1b2430);
}
.chan-chart-empty {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  color: var(--text-muted, #8b98a5); font-size: 13px;
}
</style>
