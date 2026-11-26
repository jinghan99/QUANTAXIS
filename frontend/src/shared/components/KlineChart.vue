<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle,
  createChart, createSeriesMarkers,
  type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type Time,
} from 'lightweight-charts'
import type { Bar } from '../../api/market'
import type { ChanLayerSegment, ChartMarker, ChanLayers } from './chartTypes'
import { drawZoneBox, snapToBar, zoneVisibleInBars } from './chanOverlay'
import {
  computeAutoViewport, isoDateFromTime, normalizeBars, spanDays, tickLabel, zoomRange,
} from './klineViewport'
import {
  CHAN_FIELDS, CHAN_INDICATORS, DEFAULT_MA_PERIODS, MA_COLORS, MA_PERIOD_OPTIONS, MA_PRESETS,
  SUB_FIELDS, SUB_INDICATORS, defaultPreferences, normalizeMaPeriods, parsePreferences,
  samePeriods, serializePreferences,
  type ChanIndicatorKey, type ChanPreferences, type IndicatorKey, type IndicatorPreferences,
  type SubIndicatorKey,
} from './indicatorCatalog'

const props = withDefaults(defineProps<{
  bars: Bar[]
  height?: number
  compact?: boolean
  advanced?: boolean
  markers?: ChartMarker[]
  /** Changing this key resets the auto viewport (security/window/period). */
  viewportKey?: string
  /** Daily bars use business-day strings; 60-minute bars use ISO datetimes. */
  timeMode?: 'date' | 'datetime'
  volumeUnit?: string
  /** Browser-local preference key; empty disables persistence. */
  indicatorKey?: string
  /** 缠论结构图层；由调用方从 `/chan/chart` 映射后传入。 */
  chan?: ChanLayers | null
  /** 为 true 时工具箱显示「缠论结构」分组（未接入的页面不显示空开关）。 */
  chanAvailable?: boolean
  /** 结构口径说明（复权、窗口等），显示在工具箱内。 */
  chanNote?: string
  /** 首次使用（无本地偏好）时的缠论图层默认值；用户手动切换后以本地偏好为准。 */
  defaultChan?: Partial<ChanPreferences>
}>(), {
  height: 380,
  compact: false,
  advanced: false,
  markers: () => [],
  viewportKey: '',
  timeMode: 'date',
  volumeUnit: '',
  indicatorKey: '',
  chan: null,
  chanAvailable: false,
  chanNote: '',
})

type Toggle = IndicatorKey
type EditableSeries = ISeriesApi<'Line'> | ISeriesApi<'Histogram'>

interface PlotPoint { time: Time; value: number; color?: string }
interface SecondarySpec {
  pane: number
  kind: 'line' | 'histogram'
  title: string
  color?: string
  priceFormat?: { type: 'volume' }
  points: PlotPoint[]
  prepare?: (series: EditableSeries) => void
}
interface LegendMa { period: number; color: string; value: number | null }

/** 副图固定高度：主图不参与分配，每开一个副图总高向下 +110px（与缠论图一致）。 */
const SUB_PANE_HEIGHT = 110

function fallbackPreferences(): IndicatorPreferences {
  const maPeriods = props.advanced ? [...DEFAULT_MA_PERIODS] : [5, 10, 20]
  const base = { ...defaultPreferences(maPeriods), vol: !props.compact }
  if (props.defaultChan) base.chan = { ...base.chan, ...props.defaultChan }
  return base
}

function preferenceKey(): string {
  return props.indicatorKey ? `qa.kline.indicators.v1:${props.indicatorKey}` : ''
}

function loadPreferences(): IndicatorPreferences {
  const fallback = fallbackPreferences()
  const key = preferenceKey()
  if (!key || typeof window === 'undefined') return fallback
  try {
    return parsePreferences(window.localStorage.getItem(key), fallback)
  } catch {
    return fallback
  }
}

const preferences = ref<IndicatorPreferences>(loadPreferences())
const selected = computed<Toggle[]>(() => {
  const keys: Toggle[] = []
  if (preferences.value.boll) keys.push('BOLL')
  for (const item of SUB_INDICATORS) {
    if (preferences.value[SUB_FIELDS[item.key]]) keys.push(item.key)
  }
  return keys
})
const maPeriods = computed(() => preferences.value.maPeriods)
const subKeys = computed<SubIndicatorKey[]>(() => SUB_INDICATORS
  .filter(item => preferences.value[SUB_FIELDS[item.key]])
  .map(item => item.key))
const totalHeight = computed(() => props.height + subKeys.value.length * SUB_PANE_HEIGHT)
const chanPreferences = computed(() => preferences.value.chan)
const chanActiveCount = computed(() => CHAN_INDICATORS
  .filter(item => chanPreferences.value[CHAN_FIELDS[item.key]]).length)
const toolboxOpen = ref(false)
const toolboxRef = ref<HTMLDivElement | null>(null)
const container = ref<HTMLDivElement | null>(null)
const chanCanvas = ref<HTMLCanvasElement | null>(null)
const legend = ref('-')
const chartBars = computed(() => normalizeBars(props.bars))
const chanDates = computed(() => chartBars.value.map(bar => bar.date))
const ignoredBars = computed(() => Math.max(0, props.bars.length - chartBars.value.length))
const dataSpanDays = computed(() => spanDays(chartBars.value[0]?.date, chartBars.value.at(-1)?.date))
const maLegend = computed<LegendMa[]>(() => {
  const bars = chartBars.value
  return maPeriods.value.map(period => {
    const color = MA_COLORS[period] ?? '#94a3b8'
    if (bars.length < period) return { period, color, value: null }
    const recent = bars.slice(-period)
    return { period, color, value: recent.reduce((sum, bar) => sum + bar.close, 0) / period }
  })
})
const activeChips = computed<Array<{ key: string; label: string }>>(() => {
  const chips: Array<{ key: string; label: string }> = []
  if (maPeriods.value.length) chips.push({ key: 'MA', label: `均线 ${maPeriods.value.join('/')}` })
  if (preferences.value.boll) chips.push({ key: 'BOLL', label: '布林带' })
  for (const item of SUB_INDICATORS) {
    if (preferences.value[SUB_FIELDS[item.key]]) chips.push({ key: item.key, label: item.label })
  }
  if (props.chanAvailable) {
    for (const item of CHAN_INDICATORS) {
      if (chanPreferences.value[CHAN_FIELDS[item.key]]) {
        chips.push({ key: `CHAN:${item.key}`, label: `缠论${item.label}` })
      }
    }
  }
  return chips
})
const activeIndicatorCount = computed(() =>
  (maPeriods.value.length ? 1 : 0) + selected.value.length + chanActiveCount.value)

let chart: IChartApi | null = null
let candles: ISeriesApi<'Candlestick'> | null = null
let markerApi: ISeriesMarkersPluginApi<Time> | null = null
let secondary: EditableSeries[] = []
let resizeObserver: ResizeObserver | null = null
let autoFitFrame = 0
let lastBars: Bar[] = []
let lastViewportKey = props.viewportKey
let autoFitPending = true
let followAutoView = true
let chanFrame = 0
let chanLastDrawAt = 0
let chanSignature = ''

function toTime(value: string): Time {
  if (props.timeMode !== 'datetime') return value as Time
  const parsed = Date.parse(value.includes('T') ? value : value.replace(' ', 'T'))
  if (!Number.isFinite(parsed)) return value as Time
  return Math.floor(parsed / 1000) as Time
}

function displayDate(value: string): string {
  return props.timeMode === 'datetime' ? value.replace('T', ' ').slice(0, 16) : value
}

/** 缠论结构时间是 `YYYY-MM-DD 00:00:00`；日线口径只取自然日，避免坐标找不到。 */
function chanTime(value: string): Time {
  if (props.timeMode !== 'datetime') return value.slice(0, 10) as Time
  return toTime(value)
}

function formatIntraday(time: Time): string {
  if (typeof time !== 'number') return String(time)
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false,
  }).format(new Date(time * 1000))
}

function tickDate(time: Time): string {
  return isoDateFromTime(time)
}

function formatTick(time: Time): string {
  if (props.timeMode === 'datetime') return formatIntraday(time)
  return tickLabel(time, dataSpanDays.value)
}

function token(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return value || fallback
}

function ma(bars: Bar[], period: number): PlotPoint[] {
  const output: PlotPoint[] = []
  let sum = 0
  for (let index = 0; index < bars.length; index += 1) {
    sum += bars[index].close
    if (index >= period) sum -= bars[index - period].close
    if (index < period - 1) continue
    output.push({ time: toTime(bars[index].date), value: sum / period })
  }
  return output
}

function volumeMa(bars: Bar[], period: number): PlotPoint[] {
  const output: PlotPoint[] = []
  let sum = 0
  for (let index = 0; index < bars.length; index += 1) {
    sum += bars[index].vol
    if (index >= period) sum -= bars[index - period].vol
    if (index < period - 1) continue
    output.push({ time: toTime(bars[index].date), value: sum / period })
  }
  return output
}

function boll(bars: Bar[], period = 20, multiplier = 2) {
  const output: { time: Time; upper: number; mid: number; lower: number }[] = []
  for (let index = period - 1; index < bars.length; index += 1) {
    const slice = bars.slice(index - period + 1, index + 1).map(bar => bar.close)
    const mid = slice.reduce((sum, value) => sum + value, 0) / period
    const variance = slice.reduce((sum, value) => sum + (value - mid) ** 2, 0) / period
    const std = Math.sqrt(variance)
    output.push({ time: toTime(bars[index].date), mid, upper: mid + multiplier * std, lower: mid - multiplier * std })
  }
  return output
}

function ema(values: number[], period: number) {
  if (!values.length) return []
  const k = 2 / (period + 1)
  const output = [values[0]]
  for (let index = 1; index < values.length; index += 1) output.push(values[index] * k + output[index - 1] * (1 - k))
  return output
}

function macd(bars: Bar[], up: string, down: string) {
  if (bars.length < 26) return { dif: [] as PlotPoint[], dea: [] as PlotPoint[], hist: [] as PlotPoint[] }
  const closes = bars.map(bar => bar.close)
  const ema12 = ema(closes, 12)
  const ema26 = ema(closes, 26)
  const dif = ema12.map((value, index) => value - ema26[index])
  const dea = ema(dif, 9)
  return {
    dif: dif.map((value, index) => ({ time: toTime(bars[index].date), value })),
    dea: dea.map((value, index) => ({ time: toTime(bars[index].date), value })),
    hist: dif.map((value, index) => ({
      time: toTime(bars[index].date),
      value: (value - dea[index]) * 2,
      color: value - dea[index] >= 0 ? up : down,
    })),
  }
}

function rsi(bars: Bar[], period = 14): PlotPoint[] {
  if (bars.length < period) return []
  const output: PlotPoint[] = []
  for (let index = period; index < bars.length; index += 1) {
    let up = 0
    let down = 0
    for (let j = index - period + 1; j <= index; j += 1) {
      const diff = bars[j].close - bars[j - 1].close
      if (diff > 0) up += diff
      else down -= diff
    }
    const value = up + down === 0 ? Number.NaN : up / (up + down) * 100
    if (Number.isFinite(value)) output.push({ time: toTime(bars[index].date), value })
  }
  return output
}

function kdj(bars: Bar[], period = 9) {
  if (bars.length < period) return { k: [] as PlotPoint[], d: [] as PlotPoint[], j: [] as PlotPoint[] }
  const k: PlotPoint[] = []
  const d: PlotPoint[] = []
  const j: PlotPoint[] = []
  let lastK = 50
  let lastD = 50
  for (let index = period - 1; index < bars.length; index += 1) {
    const slice = bars.slice(index - period + 1, index + 1)
    const high = Math.max(...slice.map(bar => bar.high))
    const low = Math.min(...slice.map(bar => bar.low))
    const close = bars[index].close
    const rsv = high === low ? 50 : (close - low) / (high - low) * 100
    lastK = (2 / 3) * lastK + (1 / 3) * rsv
    lastD = (2 / 3) * lastD + (1 / 3) * lastK
    k.push({ time: toTime(bars[index].date), value: lastK })
    d.push({ time: toTime(bars[index].date), value: lastD })
    j.push({ time: toTime(bars[index].date), value: 3 * lastK - 2 * lastD })
  }
  return { k: k as PlotPoint[], d: d as PlotPoint[], j: j as PlotPoint[] }
}

/** 把缠论笔/线段裁剪到当前 K 线窗口，避免新增窗口外的 series 时间点改变时间轴。 */
function atr(bars: Bar[], period = 14): PlotPoint[] {
  // 真实波幅：max(高-低, |高-前收|, |低-前收|)；首个 ATR 取 period 个 TR 的均值，
  // 之后按 Wilder 平滑。不足 period+1 根时不输出，避免画出虚假起点。
  if (period <= 0 || bars.length <= period) return []
  const trueRange = (index: number): number => {
    const bar = bars[index]
    const previous = bars[index - 1].close
    return Math.max(
      bar.high - bar.low,
      Math.abs(bar.high - previous),
      Math.abs(bar.low - previous),
    )
  }
  const output: PlotPoint[] = []
  let sum = 0
  for (let index = 1; index <= period; index += 1) sum += trueRange(index)
  let value = sum / period
  if (Number.isFinite(value)) output.push({ time: toTime(bars[period].date), value })
  for (let index = period + 1; index < bars.length; index += 1) {
    value = (value * (period - 1) + trueRange(index)) / period
    if (Number.isFinite(value)) output.push({ time: toTime(bars[index].date), value })
  }
  return output
}

function chanPolyline(segments?: ChanLayerSegment[]): PlotPoint[] {
  const bars = chartBars.value
  if (!segments?.length || !bars.length) return []
  const dates = bars.map(bar => bar.date)
  const first = dates[0]
  const last = dates[dates.length - 1]
  const points: PlotPoint[] = []
  for (const segment of segments) {
    if (!segment.sdt || !segment.edt) continue
    if (segment.edt.slice(0, 10) < first || segment.sdt.slice(0, 10) > last) continue
    const start = snapToBar(segment.sdt, dates, 'start')
    const end = snapToBar(segment.edt, dates, 'end')
    if (!start || !end) continue
    if (!points.length || String(points[points.length - 1].time) !== String(toTime(start))) {
      points.push({ time: toTime(start), value: segment.start })
    }
    points.push({ time: toTime(end), value: segment.end })
  }
  return points
}

function buildSecondarySpecs(): SecondarySpec[] {
  const bars = chartBars.value
  const up = token('--color-up', '#ff3d71')
  const down = token('--color-down', '#00e676')
  const specs: SecondarySpec[] = []
  let pane = 1
  if (selected.value.includes('VOL')) {
    specs.push({
      pane, kind: 'histogram', title: props.compact ? '' : `VOL${props.volumeUnit ? ' ' + props.volumeUnit : ''}`,
      priceFormat: { type: 'volume' },
      points: bars.map(bar => ({
        time: toTime(bar.date),
        value: bar.vol,
        color: bar.close >= bar.open ? `${up}66` : `${down}66`,
      })),
    })
    specs.push({ pane, kind: 'line', title: props.compact ? '' : 'VMA5', color: '#3b82f6', points: volumeMa(bars, 5) })
    specs.push({ pane, kind: 'line', title: props.compact ? '' : 'VMA10', color: '#eab308', points: volumeMa(bars, 10) })
    pane += 1
  }
  if (selected.value.includes('MACD')) {
    const values = macd(bars, up, down)
    specs.push({ pane, kind: 'line', title: 'DIF', color: '#3b82f6', points: values.dif })
    specs.push({ pane, kind: 'line', title: 'DEA', color: '#eab308', points: values.dea })
    specs.push({ pane, kind: 'histogram', title: 'MACD', points: values.hist })
    pane += 1
  }
  if (selected.value.includes('RSI')) {
    specs.push({
      pane, kind: 'line', title: 'RSI14', color: '#a855f7', points: rsi(bars),
      prepare: series => {
        series.applyOptions({
          autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
        })
        for (const value of [30, 70]) {
          series.createPriceLine({
            price: value, color: token('--border-color', '#2d3a4f'),
            lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false,
          })
        }
      },
    })
    pane += 1
  }
  if (selected.value.includes('KDJ')) {
    const values = kdj(bars)
    specs.push({ pane, kind: 'line', title: 'K', color: '#3b82f6', points: values.k })
    specs.push({ pane, kind: 'line', title: 'D', color: '#eab308', points: values.d })
    specs.push({ pane, kind: 'line', title: 'J', color: '#f43f5e', points: values.j })
    pane += 1
  }
  if (selected.value.includes('ATR')) {
    specs.push({ pane, kind: 'line', title: 'ATR14', color: '#22d3ee', points: atr(bars) })
    pane += 1
  }
  if (maPeriods.value.length) {
    for (const period of maPeriods.value) {
      specs.push({
        pane: 0, kind: 'line', title: props.compact ? '' : `MA${period}`,
        color: MA_COLORS[period] ?? '#94a3b8', points: ma(bars, period),
      })
    }
  }
  if (selected.value.includes('BOLL')) {
    const values = boll(bars)
    specs.push({ pane: 0, kind: 'line', title: 'BOLL-U', color: '#9ca3af', points: values.map(row => ({ time: row.time, value: row.upper })) })
    specs.push({ pane: 0, kind: 'line', title: 'BOLL-M', color: '#9ca3af', points: values.map(row => ({ time: row.time, value: row.mid })) })
    specs.push({ pane: 0, kind: 'line', title: 'BOLL-L', color: '#9ca3af', points: values.map(row => ({ time: row.time, value: row.lower })) })
  }
  if (props.chanAvailable && props.chan) {
    if (chanPreferences.value.bi) {
      specs.push({
        pane: 0, kind: 'line', title: props.compact ? '' : '笔', color: '#f0b429',
        points: chanPolyline(props.chan.bi),
      })
    }
    if (chanPreferences.value.xd) {
      specs.push({
        pane: 0, kind: 'line', title: props.compact ? '' : '线段', color: '#5aa9e6',
        points: chanPolyline(props.chan.xd),
      })
    }
  }
  return specs
}

function applyPaneRatios(): void {
  if (!chart) return
  const panes = chart.panes()
  if (panes.length <= 1) return
  // 主图与副图按固定像素分配：主图恒等于 height，每个副图 110px。
  panes[0]?.setStretchFactor(props.height)
  subKeys.value.forEach((_key, index) => {
    panes[index + 1]?.setStretchFactor(SUB_PANE_HEIGHT)
  })
}

function chanX(date: string, edge: 'start' | 'end'): number | null {
  if (!chart) return null
  const snapped = snapToBar(date, chanDates.value, edge)
  if (!snapped) return null
  return chart.timeScale().timeToCoordinate(chanTime(snapped))
}

/** 中枢画在独立 canvas 上，与缠论图同一套坐标/DPR 口径。 */
function drawChanZones(): void {
  const canvas = chanCanvas.value
  const host = container.value
  if (!canvas || !host || !chart || !candles) return
  const width = host.clientWidth
  const height = host.clientHeight
  if (width <= 0 || height <= 0) return
  const ratio = window.devicePixelRatio || 1
  const attrW = Math.max(1, Math.floor(width * ratio))
  const attrH = Math.max(1, Math.floor(height * ratio))
  if (canvas.width !== attrW) canvas.width = attrW
  if (canvas.height !== attrH) canvas.height = attrH
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  ctx.clearRect(0, 0, width, height)
  if (!props.chanAvailable || !props.chan || !chanPreferences.value.zs) return

  const first = chanDates.value[0]
  const last = chanDates.value[chanDates.value.length - 1]
  const stroke = token('--chan-zone', 'rgba(123, 97, 255, 0.75)')
  for (const zone of props.chan.zs ?? []) {
    if (!zoneVisibleInBars(zone.sdt, zone.edt, first, last)) continue
    const x1 = chanX(zone.sdt, 'start')
    const x2 = chanX(zone.edt, 'end')
    const y1 = candles.priceToCoordinate(zone.zg)
    const y2 = candles.priceToCoordinate(zone.zd)
    if (x1 === null || x2 === null || y1 === null || y2 === null) continue
    drawZoneBox(ctx, {
      left: Math.min(x1, x2),
      top: Math.min(y1, y2),
      width: Math.abs(x2 - x1),
      height: Math.abs(y2 - y1),
      zy: zone.zz != null ? candles.priceToCoordinate(zone.zz) : null,
      style: {
        fill: token('--chan-zone-fill', 'rgba(123, 97, 255, 0.12)'),
        stroke,
        axis: token('--chan-zone-axis', 'rgba(123, 97, 255, 0.45)'),
      },
      label: zone.level ? `L${zone.level}` : '',
      labelColor: stroke,
    })
  }
}

function chanViewSignature(): string {
  if (!chart || !candles) return ''
  const range = chart.timeScale().getVisibleLogicalRange()
  const host = container.value
  const anchor = props.bars.length ? candles.priceToCoordinate(props.bars[0].low) : null
  return [
    range ? `${range.from.toFixed(2)}:${range.to.toFixed(2)}` : '-',
    anchor === null ? '-' : anchor.toFixed(1),
    host ? `${host.clientWidth}x${host.clientHeight}` : '-',
    window.devicePixelRatio || 1,
    props.chanAvailable ? 1 : 0,
    chanPreferences.value.zs ? 1 : 0,
    props.chan?.zs?.length ?? 0,
    totalHeight.value,
  ].join('|')
}

function tickChan(now: number): void {
  chanFrame = requestAnimationFrame(tickChan)
  if (now - chanLastDrawAt < 100) return
  const signature = chanViewSignature()
  if (signature === chanSignature) return
  chanSignature = signature
  chanLastDrawAt = now
  drawChanZones()
}

function ensureChanLoop(): void {
  if (chanFrame || typeof window === 'undefined') return
  // 没有中枢时不需要轮询重绘；数据到达后由 watch 再次启动。
  if (!props.chanAvailable || !props.chan?.zs?.length || !chanPreferences.value.zs) return
  chanFrame = requestAnimationFrame(tickChan)
}

function stopChanLoop(): void {
  if (!chanFrame) return
  cancelAnimationFrame(chanFrame)
  chanFrame = 0
}

function renderSecondary(): void {
  if (!chart) return
  for (const series of secondary) chart.removeSeries(series)
  secondary = []
  for (const spec of buildSecondarySpecs()) {
    const series = spec.kind === 'line'
      ? chart.addSeries(LineSeries, {
          color: spec.color, lineWidth: 1, title: spec.title,
          priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
        }, spec.pane)
      : chart.addSeries(HistogramSeries, {
          title: spec.title, priceFormat: spec.priceFormat,
          priceLineVisible: false, lastValueVisible: false,
        }, spec.pane)
    spec.prepare?.(series)
    series.setData(spec.points as never)
    secondary.push(series)
  }
  applyPaneRatios()
}

function updateSecondaryData(): void {
  if (!chart) return
  const specs = buildSecondarySpecs()
  if (specs.length !== secondary.length) { renderSecondary(); return }
  specs.forEach((spec, index) => secondary[index]?.setData(spec.points as never))
}

function syncMarkers(): void {
  if (!candles) return
  const dates = new Set(chartBars.value.map(bar => String(toTime(bar.date))))
  const up = token('--color-up', '#ff3d71')
  const down = token('--color-down', '#00e676')
  const text = token('--text-muted', '#64748b')
  const markers = props.markers
    .filter(marker => dates.has(String(toTime(marker.time))))
    .map(marker => ({
      time: toTime(marker.time),
      position: marker.tone === 'down' ? 'aboveBar' as const : 'belowBar' as const,
      color: marker.tone === 'down' ? down : marker.tone === 'up' ? up : text,
      shape: marker.tone === 'down' ? 'arrowDown' as const : marker.tone === 'up' ? 'arrowUp' as const : 'circle' as const,
      text: marker.text,
    }))
  const seen = new Set(markers.map(marker => `${marker.time}|${marker.position}|${marker.text ?? ''}`))
  if (props.chanAvailable && props.chan) {
    if (chanPreferences.value.signals) {
      for (const signal of props.chan.signals ?? []) {
        const time = chanTime(signal.dt)
        if (!dates.has(String(time))) continue
        const position = signal.direction > 0 ? 'belowBar' as const : 'aboveBar' as const
        const key = `${time}|${position}|${signal.text}`
        if (seen.has(key)) continue
        seen.add(key)
        markers.push({
          time,
          position,
          color: signal.direction > 0 ? up : down,
          shape: 'circle' as const,
          text: signal.text,
        })
      }
    }
    if (chanPreferences.value.fx) {
      for (const fx of props.chan.fx ?? []) {
        const time = chanTime(fx.dt)
        if (!dates.has(String(time))) continue
        const position = fx.mark === 'G' ? 'aboveBar' as const : 'belowBar' as const
        const key = `${time}|${position}|fx`
        if (seen.has(key)) continue
        seen.add(key)
        markers.push({
          time,
          position,
          color: fx.grade === 'strong' ? '#f0b429' : text,
          shape: fx.mark === 'G' ? 'arrowDown' as const : 'arrowUp' as const,
          text: '',
        })
      }
    }
  }
  markers.sort((a, b) => String(a.time).localeCompare(String(b.time)))
  if (!markerApi) markerApi = createSeriesMarkers(candles, markers)
  else markerApi.setMarkers(markers)
}

function renderLegend(bar: Bar | undefined): void {
  if (!bar) { legend.value = '-'; return }
  legend.value = `${displayDate(bar.date)}  开 ${bar.open.toFixed(2)}  高 ${bar.high.toFixed(2)}  低 ${bar.low.toFixed(2)}  收 ${bar.close.toFixed(2)}  量 ${bar.vol.toLocaleString('zh-CN')}${props.volumeUnit ? ' ' + props.volumeUnit : ''}`
}

function applyCandleData(): void {
  if (!candles) return
  const bars = chartBars.value
  const up = token('--color-up', '#ff3d71')
  const down = token('--color-down', '#00e676')
  candles.setData(bars.map(bar => ({
    time: toTime(bar.date), open: bar.open, high: bar.high, low: bar.low, close: bar.close,
  })))
  const last = bars.at(-1)
  if (last) candles.applyOptions({ priceLineColor: last.close >= last.open ? up : down })
}

function applyAutoViewport(): void {
  if (!chart || !container.value) return
  const bars = chartBars.value
  if (!bars.length) return
  const width = chart.timeScale().width()
    || Math.max(0, container.value.clientWidth - (props.compact ? 52 : 72))
  const viewport = computeAutoViewport({ barCount: bars.length, width, compact: props.compact })
  if (!viewport) return
  chart.timeScale().setVisibleLogicalRange(viewport.range)
  autoFitPending = false
}

function scheduleAutoFit(): void {
  if (autoFitFrame) cancelAnimationFrame(autoFitFrame)
  autoFitFrame = requestAnimationFrame(() => {
    autoFitFrame = 0
    if (!chart) return
    if (chart.timeScale().width() < 10 && container.value) {
      autoFitFrame = requestAnimationFrame(() => {
        autoFitFrame = 0
        applyAutoViewport()
      })
      return
    }
    applyAutoViewport()
  })
}

function updateChartData(): void {
  if (!chart || !candles) return
  const bars = chartBars.value
  const previousRange = chart.timeScale().getVisibleLogicalRange()
  const previousLength = lastBars.length
  const wasAtRightEdge = previousRange ? previousRange.to >= previousLength - 0.5 : true
  const viewportChanged = props.viewportKey !== lastViewportKey
  const shouldAutoFit = autoFitPending || viewportChanged || (previousLength === 0 && bars.length > 0)

  applyCandleData()
  updateSecondaryData()
  syncMarkers()
  renderLegend(bars.at(-1))
  lastBars = bars.slice()
  lastViewportKey = props.viewportKey

  if (shouldAutoFit) {
    autoFitPending = true
    scheduleAutoFit()
    return
  }
  if (previousRange && previousLength > 0 && bars.length !== previousLength && wasAtRightEdge) {
    const shift = bars.length - previousLength
    chart.timeScale().setVisibleLogicalRange({
      from: previousRange.from + shift,
      to: previousRange.to + shift,
    })
    return
  }
  if (previousRange) chart.timeScale().setVisibleLogicalRange(previousRange)
}

function refreshIndicators(): void {
  const range = chart?.timeScale().getVisibleLogicalRange() ?? null
  renderSecondary()
  if (range) chart?.timeScale().setVisibleLogicalRange(range)
  chanSignature = ''
  drawChanZones()
  ensureChanLoop()
}

function setPreferences(patch: Partial<IndicatorPreferences>): void {
  preferences.value = { ...preferences.value, ...patch }
  refreshIndicators()
}

function periodMissing(period: number): boolean {
  return chartBars.value.length < period
}

function isSubActive(key: SubIndicatorKey): boolean {
  return preferences.value[SUB_FIELDS[key]]
}

function isChanActive(key: ChanIndicatorKey): boolean {
  return chanPreferences.value[CHAN_FIELDS[key]]
}

function setChanValue(field: keyof typeof chanPreferences.value, value: boolean): void {
  preferences.value = {
    ...preferences.value,
    chan: { ...preferences.value.chan, [field]: value },
  }
  refreshIndicators()
}

function toggleChan(key: ChanIndicatorKey): void {
  if (!props.chanAvailable || !props.chan) return
  const field = CHAN_FIELDS[key]
  setChanValue(field, !preferences.value.chan[field])
}

function presetActive(periods: number[]): boolean {
  return samePeriods(maPeriods.value, periods)
}

function applyPreset(periods: number[]): void {
  setPreferences({ maPeriods: normalizeMaPeriods(periods), boll: false })
}

function toggleMaPeriod(period: number): void {
  const exists = maPeriods.value.includes(period)
  const next = exists
    ? maPeriods.value.filter(item => item !== period)
    : normalizeMaPeriods([...maPeriods.value, period])
  setPreferences({ maPeriods: next, boll: next.length ? false : preferences.value.boll })
}

function toggleIndicator(key: Toggle): void {
  if (key === 'BOLL') {
    const boll = !preferences.value.boll
    setPreferences(boll ? { boll: true, maPeriods: [] } : { boll: false })
    return
  }
  const field = SUB_FIELDS[key]
  setPreferences({ [field]: !preferences.value[field] } as Partial<IndicatorPreferences>)
}

function disableGroup(key: string): void {
  if (key === 'MA') {
    setPreferences({ maPeriods: [] })
    return
  }
  if (key === 'BOLL') {
    setPreferences({ boll: false })
    return
  }
  if (key.startsWith('CHAN:')) {
    const item = key.slice(5) as ChanIndicatorKey
    if (CHAN_FIELDS[item]) setChanValue(CHAN_FIELDS[item], false)
    return
  }
  const field = SUB_FIELDS[key as SubIndicatorKey]
  setPreferences({ [field]: false } as Partial<IndicatorPreferences>)
}

function onDocumentPointerDown(event: PointerEvent): void {
  if (!toolboxOpen.value) return
  const target = event.target as Node | null
  if (target && toolboxRef.value?.contains(target)) return
  toolboxOpen.value = false
}

function onDocumentKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && toolboxOpen.value) toolboxOpen.value = false
}

function savePreferences(): void {
  const key = preferenceKey()
  if (!key || typeof window === 'undefined') return
  try {
    window.localStorage.setItem(key, serializePreferences(preferences.value))
  } catch {
    // 隐私模式或存储配额不足时降级为仅当前会话，不影响图表。
  }
}

function zoomBy(factor: number): void {
  if (!chart) return
  const range = chart.timeScale().getVisibleLogicalRange()
  if (!range) return
  followAutoView = false
  autoFitPending = false
  chart.timeScale().setVisibleLogicalRange(zoomRange(range, factor))
}

function resetView(): void {
  followAutoView = true
  autoFitPending = true
  scheduleAutoFit()
}

function markManualView(): void {
  followAutoView = false
  autoFitPending = false
}

function create(): void {
  if (!container.value) return
  const up = token('--color-up', '#ff3d71')
  const down = token('--color-down', '#00e676')
  const border = token('--border-color', '#2d3a4f')
  const text = token('--text-muted', '#64748b')
  chart = createChart(container.value, {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: 'transparent' },
      textColor: text,
      fontFamily: token('--font-mono', 'monospace'),
      fontSize: props.compact ? 9 : 11,
      attributionLogo: true,
      panes: {
        enableResize: !props.compact,
        separatorColor: border,
        separatorHoverColor: token('--color-primary', '#22d3ee'),
      },
    },
    grid: {
      vertLines: { color: 'rgba(45,58,79,0.35)' },
      horzLines: { color: 'rgba(45,58,79,0.35)' },
    },
    rightPriceScale: {
      borderColor: border,
      autoScale: true,
      entireTextOnly: true,
      minimumWidth: 56,
      scaleMargins: { top: 0.1, bottom: 0.1 },
    },
    localization: { locale: 'zh-CN', timeFormatter: (time: Time) => tickDate(time) },
    timeScale: {
      borderColor: border,
      timeVisible: false,
      rightOffset: props.compact ? 1 : 3,
      minBarSpacing: 0.5,
      maxBarSpacing: 80,
      fixLeftEdge: false,
      fixRightEdge: false,
      lockVisibleTimeRangeOnResize: true,
      shiftVisibleRangeOnNewBar: true,
      tickMarkMaxCharacterLength: 8,
      tickMarkFormatter: (time: Time) => formatTick(time),
    },
    crosshair: { mode: CrosshairMode.Normal },
    handleScroll: props.compact ? false : {
      mouseWheel: true,
      pressedMouseMove: true,
      horzTouchDrag: true,
      vertTouchDrag: false,
    },
    handleScale: props.compact ? false : {
      mouseWheel: true,
      pinch: true,
      axisPressedMouseMove: { time: true, price: true },
      axisDoubleClickReset: { time: true, price: true },
    },
    kineticScroll: { touch: !props.compact, mouse: false },
  })
  candles = chart.addSeries(CandlestickSeries, {
    upColor: up, wickUpColor: up, borderUpColor: up,
    downColor: down, wickDownColor: down, borderDownColor: down,
    priceLineVisible: true, lastValueVisible: true, priceLineStyle: LineStyle.Dashed,
    priceFormat: { type: 'price', precision: 2, minMove: 0.01 },
  }, 0)
  chart.subscribeCrosshairMove(param => {
    if (!param.time) {
      renderLegend(chartBars.value.at(-1))
      return
    }
    const iso = isoDateFromTime(param.time)
    const bar = props.timeMode === 'datetime'
      ? chartBars.value.find(item => String(toTime(item.date)) === String(param.time))
      : chartBars.value.find(item => item.date === iso)
    renderLegend(bar)
  })
}

onMounted(() => {
  create()
  renderSecondary()
  updateChartData()
  document.addEventListener('pointerdown', onDocumentPointerDown)
  document.addEventListener('keydown', onDocumentKeydown)
  if (container.value && !props.compact) {
    container.value.addEventListener('wheel', markManualView, { passive: true })
    container.value.addEventListener('pointerdown', markManualView)
  }
  if (container.value && typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => {
      if (followAutoView) scheduleAutoFit()
      chanSignature = ''
      drawChanZones()
    })
    resizeObserver.observe(container.value)
  }
  if (props.chanAvailable) ensureChanLoop()
  scheduleAutoFit()
})

watch(() => props.bars, updateChartData, { deep: false })
watch(() => props.markers, syncMarkers, { deep: false })
watch(() => props.viewportKey, () => {
  lastViewportKey = props.viewportKey
  followAutoView = true
  autoFitPending = true
  scheduleAutoFit()
})
watch(totalHeight, () => {
  // autoSize 由容器尺寸驱动；这里只需让中枢层跟随新的窗格高度重绘。
  chanSignature = ''
  drawChanZones()
})
watch(() => [props.chan, props.chanAvailable, chanPreferences.value], () => {
  syncMarkers()
  chanSignature = ''
  drawChanZones()
  if (props.chanAvailable) ensureChanLoop()
}, { deep: true })
watch(preferences, savePreferences, { deep: true })
watch(() => props.indicatorKey, () => {
  preferences.value = loadPreferences()
  refreshIndicators()
})

onBeforeUnmount(() => {
  if (autoFitFrame) cancelAnimationFrame(autoFitFrame)
  autoFitFrame = 0
  stopChanLoop()
  document.removeEventListener('pointerdown', onDocumentPointerDown)
  document.removeEventListener('keydown', onDocumentKeydown)
  container.value?.removeEventListener('wheel', markManualView)
  container.value?.removeEventListener('pointerdown', markManualView)
  resizeObserver?.disconnect()
  resizeObserver = null
  chart?.remove()
  chart = null
  candles = null
  markerApi = null
  secondary = []
})
</script>

<template>
  <div class="kline-wrap">
    <div v-if="!compact" class="kline-toolbar">
      <div v-if="advanced" ref="toolboxRef" class="kline-toolbox-wrap">
        <button type="button" class="kline-toolbox-trigger" :class="{ active: toolboxOpen }"
                aria-haspopup="dialog" :aria-expanded="toolboxOpen"
                data-testid="indicator-toolbox-trigger" @click.stop="toolboxOpen = !toolboxOpen">
          <span class="kline-toolbox-icon" aria-hidden="true">▦</span>
          指标工具箱
          <span class="kline-toolbox-count">{{ activeIndicatorCount }}</span>
        </button>
        <div v-if="toolboxOpen" class="kline-toolbox" role="dialog" aria-label="指标工具箱"
             data-testid="indicator-toolbox">
          <div class="kline-toolbox-head">
            <strong>指标工具箱</strong>
            <button type="button" class="kline-toolbox-close" aria-label="关闭指标工具箱"
                    @click="toolboxOpen = false">×</button>
          </div>
          <section class="kline-toolbox-section">
            <div class="kline-toolbox-title">主图叠加 <small>MAIN</small></div>
            <div class="kline-toolbox-row">
              <span class="kline-toolbox-label">均线组</span>
              <div class="kline-preset-row">
                <button v-for="preset in MA_PRESETS" :key="preset.id" type="button"
                        class="kline-preset" :class="{ active: presetActive(preset.periods) }"
                        :title="`MA${preset.periods.join('/')}`" @click="applyPreset(preset.periods)">
                  {{ preset.label }}<small>{{ preset.hint }}</small>
                </button>
              </div>
            </div>
            <div class="kline-toolbox-row">
              <span class="kline-toolbox-label">周期</span>
              <div class="kline-period-row">
                <button v-for="period in MA_PERIOD_OPTIONS" :key="period" type="button"
                        class="kline-period"
                        :class="{ active: maPeriods.includes(period), missing: periodMissing(period) }"
                        :title="periodMissing(period) ? `当前 ${chartBars.length} 根，需 ${period} 根` : `MA${period}`"
                        @click="toggleMaPeriod(period)">MA{{ period }}</button>
              </div>
            </div>
            <p class="kline-toolbox-hint">主图均线与 BOLL 二选一；数据不足的周期不会绘制。</p>
            <button type="button" class="kline-indicator-row" :class="{ active: preferences.boll }"
                    data-indicator="BOLL" @click="toggleIndicator('BOLL')">
              <span><strong>布林带</strong> <small>BOLL(20,2)</small></span>
              <span class="kline-state">{{ preferences.boll ? '已开启' : '关闭' }}</span>
            </button>
          </section>
          <section class="kline-toolbox-section">
            <div class="kline-toolbox-title">副图 <small>SUB</small></div>
            <button v-for="item in SUB_INDICATORS" :key="item.key" type="button"
                    class="kline-indicator-row" :class="{ active: isSubActive(item.key) }"
                    :data-indicator="item.key" @click="toggleIndicator(item.key)">
              <span><strong>{{ item.label }}</strong> <small>{{ item.code }}</small><em>{{ item.description }}</em></span>
              <span class="kline-state">{{ isSubActive(item.key) ? '已开启' : '关闭' }}</span>
            </button>
          </section>
          <section v-if="chanAvailable" class="kline-toolbox-section">
            <div class="kline-toolbox-title">缠论结构 <small>CHAN</small></div>
            <button v-for="item in CHAN_INDICATORS" :key="item.key" type="button"
                    class="kline-indicator-row" :class="{ active: isChanActive(item.key), disabled: !chan }"
                    :data-chan-indicator="item.key" :disabled="!chan" @click="toggleChan(item.key)">
              <span><strong>{{ item.label }}</strong> <small>{{ item.code }}</small><em>{{ item.description }}</em></span>
              <span class="kline-state">
                {{ !chan ? '结构未加载' : isChanActive(item.key) ? '已开启' : '关闭' }}
              </span>
            </button>
            <p class="kline-toolbox-hint">
              {{ chanNote || '结构来自 /chan/chart；与主图复权口径不一致时不可叠加。' }}
            </p>
          </section>
        </div>
      </div>
      <div v-if="advanced" class="kline-active-chips">
        <span v-for="chip in activeChips" :key="chip.key" class="kline-chip">
          {{ chip.label }}
          <button type="button" :aria-label="`关闭${chip.label}`" @click="disableGroup(chip.key)">×</button>
        </span>
        <span v-if="!activeChips.length" class="kline-chip-empty">未启用指标</span>
      </div>
      <div class="kline-toolbar-right">
        <span v-if="ignoredBars" class="kline-warning" :title="`${ignoredBars} 根重复或 OHLC 非法的数据未绘制`">
          已忽略 {{ ignoredBars }} 根无效/重复 K 线
        </span>
        <div class="kline-zoom" role="group" aria-label="图表缩放">
          <button type="button" class="kline-toggle" title="缩小" aria-label="缩小" @click="zoomBy(1.25)">－</button>
          <button type="button" class="kline-toggle" title="放大" aria-label="放大" @click="zoomBy(0.8)">＋</button>
          <button type="button" class="kline-toggle" title="自动适配全部数据" aria-label="自动适配" @click="resetView">重置</button>
        </div>
        <span class="kline-legend mono">{{ legend }}</span>
      </div>
    </div>
    <div v-if="!compact && advanced && maPeriods.length" class="kline-ma-legend">
      <span v-for="item in maLegend" :key="item.period" class="kline-ma-item"
            :class="{ missing: item.value === null }"
            :style="item.value === null ? undefined : { color: item.color }">
        MA{{ item.period }}
        {{ item.value === null ? `数据不足（需 ${item.period} 根）` : item.value.toFixed(2) }}
      </span>
    </div>
    <div ref="container" class="kline-chart" :style="{ height: `${totalHeight}px` }" data-testid="kline-chart" />
    <canvas v-if="chanAvailable" ref="chanCanvas" class="kline-chan-overlay"
            :style="{ height: `${totalHeight}px` }" aria-hidden="true" />
    <div v-if="!bars.length" class="kline-empty"><span class="muted">暂无 K 线数据</span></div>
  </div>
</template>

<style scoped>
.kline-wrap { position: relative; width: 100%; min-width: 0; }
.kline-label { font-size: 10px; letter-spacing: 1px; color: var(--text-muted); margin-right: 2px; }
.kline-toolbox-wrap { position: relative; }
.kline-toolbox-trigger { display: inline-flex; align-items: center; gap: 6px; min-height: 28px; padding: 0 10px; border: 1px solid var(--border-color); border-radius: 6px; background: transparent; color: var(--text-secondary); font-size: 11px; cursor: pointer; }
.kline-toolbox-trigger:hover, .kline-toolbox-trigger.active { border-color: var(--color-primary); color: var(--color-primary); background: color-mix(in srgb, var(--color-primary) 10%, transparent); }
.kline-toolbox-icon { font-size: 12px; line-height: 1; }
.kline-toolbox-count { display: inline-grid; place-items: center; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px; background: color-mix(in srgb, var(--color-primary) 18%, transparent); color: var(--color-primary); font-size: 10px; }
.kline-toolbox { position: absolute; top: calc(100% + 6px); left: 0; z-index: 40; width: 372px; max-width: min(92vw, 420px); max-height: min(72vh, 620px); overflow-y: auto; padding: 10px; border: 1px solid var(--border-color); border-radius: 10px; background: var(--bg-elevated, var(--bg-card, #111827)); box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35); }
.kline-toolbox-head { display: flex; align-items: center; justify-content: space-between; padding-bottom: 6px; border-bottom: 1px solid var(--border-color); }
.kline-toolbox-head strong { font-size: 12px; }
.kline-toolbox-close { padding: 2px 4px; border: 0; background: transparent; color: var(--text-muted); font-size: 16px; line-height: 1; cursor: pointer; }
.kline-toolbox-close:hover { color: var(--text-primary); }
.kline-toolbox-section { padding-top: 8px; }
.kline-toolbox-section + .kline-toolbox-section { margin-top: 8px; border-top: 1px dashed var(--border-color); }
.kline-toolbox-title { display: flex; align-items: baseline; gap: 6px; margin-bottom: 6px; font-size: 11px; letter-spacing: 1px; color: var(--text-primary); }
.kline-toolbox-title small { font-size: 9px; letter-spacing: 1px; color: var(--text-muted); }
.kline-toolbox-row { display: flex; align-items: flex-start; gap: 8px; margin-bottom: 6px; }
.kline-toolbox-label { flex: 0 0 40px; padding-top: 4px; font-size: 10px; color: var(--text-muted); }
.kline-preset-row, .kline-period-row { display: flex; flex-wrap: wrap; gap: 4px; }
.kline-preset { display: inline-flex; flex-direction: column; align-items: flex-start; gap: 1px; min-height: 30px; padding: 3px 8px; border: 1px solid var(--border-color); border-radius: 6px; background: transparent; color: var(--text-secondary); font-size: 11px; cursor: pointer; }
.kline-preset small { font-size: 9px; color: var(--text-muted); }
.kline-preset:hover { border-color: var(--color-primary); color: var(--text-primary); }
.kline-preset.active { border-color: var(--color-primary); color: var(--color-primary); background: color-mix(in srgb, var(--color-primary) 12%, transparent); }
.kline-period { min-height: 24px; padding: 0 7px; border: 1px solid var(--border-color); border-radius: 5px; background: transparent; color: var(--text-secondary); font-size: 10px; cursor: pointer; }
.kline-period:hover { border-color: var(--color-primary); color: var(--text-primary); }
.kline-period.active { border-color: var(--color-primary); color: var(--color-primary); background: color-mix(in srgb, var(--color-primary) 12%, transparent); }
.kline-period.missing { border-style: dashed; }
.kline-period.missing.active { border-style: solid; }
.kline-toolbox-hint { margin: 2px 0 8px; font-size: 10px; line-height: 1.5; color: var(--text-muted); }
.kline-indicator-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; width: 100%; min-height: 34px; padding: 6px 8px; border: 1px solid transparent; border-radius: 6px; background: transparent; color: var(--text-secondary); font-size: 11px; text-align: left; cursor: pointer; }
.kline-indicator-row + .kline-indicator-row { margin-top: 3px; }
.kline-indicator-row:hover { background: var(--bg-hover); color: var(--text-primary); }
.kline-indicator-row.active { border-color: color-mix(in srgb, var(--color-primary) 45%, transparent); background: color-mix(in srgb, var(--color-primary) 10%, transparent); color: var(--text-primary); }
.kline-indicator-row strong { font-weight: 600; }
.kline-indicator-row small { margin-left: 4px; font-size: 9px; color: var(--text-muted); }
.kline-indicator-row em { display: block; margin-top: 2px; font-size: 9px; font-style: normal; color: var(--text-muted); }
.kline-state { flex: 0 0 auto; font-size: 10px; color: var(--text-muted); }
.kline-indicator-row.active .kline-state { color: var(--color-primary); }
.kline-active-chips { display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
.kline-chip { display: inline-flex; align-items: center; gap: 4px; padding: 2px 4px 2px 8px; border: 1px solid var(--border-color); border-radius: 999px; color: var(--text-secondary); font-size: 10px; }
.kline-chip button { padding: 0 2px; border: 0; background: transparent; color: var(--text-muted); font-size: 12px; line-height: 1; cursor: pointer; }
.kline-chip button:hover { color: var(--color-danger, #f43f5e); }
.kline-chip-empty { font-size: 10px; color: var(--text-muted); }
.kline-ma-legend { display: flex; flex-wrap: wrap; gap: 12px; padding: 6px 12px; border-bottom: 1px solid var(--border-color); font-family: var(--font-mono, monospace); font-size: 10px; }
.kline-ma-item { white-space: nowrap; }
.kline-ma-item.missing { color: var(--color-warning, #eab308); }
.kline-toolbar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 8px 12px; border-bottom: 1px solid var(--border-color); }
.kline-toolbar-right { margin-left: auto; display: flex; align-items: center; gap: 8px; min-width: 0; }
.kline-zoom { display: flex; align-items: center; gap: 3px; }
.kline-toggle { min-height: 26px; padding: 0 9px; border: 1px solid var(--border-color); border-radius: 5px; background: transparent; color: var(--text-secondary); font-size: 11px; cursor: pointer; }
.kline-toggle:hover { background: var(--bg-hover); color: var(--text-primary); }
.kline-toggle.active { border-color: var(--color-primary); color: var(--color-primary); background: color-mix(in srgb, var(--color-primary) 12%, transparent); }
.kline-zoom .kline-toggle { min-width: 26px; padding: 0 6px; }
.kline-warning { color: var(--color-warning, #eab308); font-size: 10px; white-space: nowrap; }
.kline-legend { color: var(--text-muted); font-size: 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.kline-chart { width: 100%; height: 100%; }
.kline-chan-overlay {
  position: absolute; left: 0; right: 0; bottom: 0;
  width: 100%; z-index: 3; pointer-events: none;
}
.kline-indicator-row.disabled { cursor: not-allowed; opacity: 0.6; }
.kline-empty { position: absolute; inset: 0; display: grid; place-items: center; font-size: 12px; pointer-events: none; }
@media (max-width: 720px) {
  .kline-toolbox-wrap { width: 100%; }
  .kline-toolbox { left: 0; right: 0; width: auto; max-width: none; }
  .kline-active-chips { order: 3; width: 100%; }
  .kline-toolbar-right { width: 100%; margin-left: 0; }
  .kline-legend { display: none; }
  .kline-zoom { margin-left: auto; }
}
</style>
