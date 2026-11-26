<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import KlineChart from '../../../shared/components/KlineChart.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import SecuritySearch from '../../../shared/components/SecuritySearch.vue'
import BacktestForm from '../../../components/strategies/vpa/BacktestForm.vue'
import RunResult from '../../../components/strategies/vpa/RunResult.vue'
import HotSecuritiesCard from '../../../components/strategies/vpa/HotSecuritiesCard.vue'
import DailyScanCard from '../../../components/strategies/vpa/DailyScanCard.vue'
import {
  getChartAnalysis, getChartBars, getDefaults, getHotSecurities, getRun, getRunRows, listLatestScans, listRuns,
  listScanRuns, recordSecurityView, submitRun, triggerScan,
  type VpaAlert, type VpaBacktestRequest, type VpaBar, type VpaChart, type VpaDefaults,
  type VpaEvent, type VpaHorizonForecast, type VpaHotSecurity, type VpaOutlook,
  type VpaRequest, type VpaRun, type VpaScanRun, type VpaScanSummary,
} from '../../../api/strategies/vpa'
import { errorMessage } from '../../../shared/api/client'
import { formatDate, formatNumber, formatPercent, formatPrice, changeClass } from '../../../shared/utils/format'
import { readLastSecurity, writeLastSecurity } from './lastViewed'
import type { Bar } from '../../../api/market'
import type { ChartMarker } from '../../../shared/components/chartTypes'
import {
  alertDetail, alertSeverityLabels, alignmentLabels, biasLabels, directionLabels,
  eventKindLabels, eventStatusLabels, evidenceGradeLabels, featureLabels, forecastBasisLabels,
  forecastModelLabels, label, patternDirectionLabels, patternLabels,
  predictiveStatusLabels, scenarioDetail, scenarioLabels, scenarioStatusLabels,
  stageLabels, strengthLabels, validationLabels,
} from './labels'

const route = useRoute()
const defaults = ref<VpaDefaults | null>(null)
const security = ref('')
const start = ref('')
const end = ref('')
const mode = ref('retrospective_reconstruction')
const timeframe = ref<'day' | '60min'>('day')
const scanTimeframe = ref<'day' | '60min'>('day')
const loading = ref(false)
const analysisLoading = ref(false)
const analysisError = ref<string | null>(null)
const lastChartRequest = ref<VpaRequest | null>(null)
let chartSeq = 0
let chartAbort: AbortController | null = null
const error = ref<string | null>(null)
const chart = ref<VpaChart | null>(null)
const runs = ref<VpaRun[]>([])
const submitting = ref(false)
const cursor = ref(0)
const playing = ref(false)
const showMarkers = ref(true)
const activeRun = ref<VpaRun | null>(null)
const runTrades = ref<Array<Record<string, unknown>>>([])
const runEvents = ref<Array<Record<string, unknown>>>([])
const runLoading = ref(false)
const hot = ref<VpaHotSecurity[]>([])
const hotLoading = ref(false)
const hotError = ref<string | null>(null)
const scanRun = ref<VpaScanRun | null>(null)
const scans = ref<VpaScanSummary[]>([])
const scanLoading = ref(false)
const scanError = ref<string | null>(null)
const scanTriggering = ref(false)
let scanTimer: number | null = null
let playTimer: number | null = null
let pollTimer: number | null = null
let runTimer: number | null = null

const bars = computed<VpaBar[]>(() => chart.value?.bars ?? [])
const securityName = computed(() => chart.value?.security_name || defaults.value?.security_name || '')
const marketLabel = computed(() => {
  const market = security.value.split(':')[0]
  if (market === 'SH') return '上海'
  if (market === 'SZ') return '深圳'
  if (market === 'BJ') return '北京'
  return '—'
})
const latestRaw = computed(() => chart.value?.latest_raw
  ?? (timeframe.value === 'day' ? defaults.value?.latest_raw : null))
const coverageLabel = computed(() => {
  const data = chart.value
  if (!data) return '—'
  if (data.coverage === 'full') return '完整覆盖'
  if (data.coverage === 'partial') return '部分覆盖'
  return '—'
})
const freshnessGap = computed(() => {
  const rawDate = latestRaw.value?.date
  if (!rawDate) return null
  return { rawDate, snapshotDate: chart.value?.snapshot_coverage?.end ?? null }
})
const coverageDescription = computed(() => {
  const data = chart.value
  if (!data) return ''
  if (timeframe.value === '60min') {
    return `请求 ${data.requested_start ?? '—'} → ${data.requested_end ?? '—'}；`
      + `60分钟 bar 实际覆盖 ${data.effective_start ?? '—'} → ${data.effective_end ?? '—'}，`
      + '不与日线信号混用。'
  }
  const base = `请求 ${data.requested_start ?? '—'} → ${data.requested_end ?? '—'}；`
    + `已按覆盖区间 ${data.effective_start ?? '—'} → ${data.effective_end ?? '—'} 加载，未用不复权数据补齐。`
  const rawDate = latestRaw.value?.date
  if (!rawDate) return base
  return `${base} 原始行情已采至 ${rawDate}，前复权快照截至 ${data.snapshot_coverage?.end ?? '—'}；`
    + '更新快照后才能看到更近的 K 线。'
})
const visibleBars = computed(() => bars.value.slice(0, cursor.value + 1))
const chartBars = computed<Bar[]>(() => visibleBars.value.map(bar => ({
  date: bar.date, open: bar.open, high: bar.high, low: bar.low, close: bar.close,
  vol: bar.volume, amount: bar.amount ?? 0,
})))
const events = computed<VpaEvent[]>(() => chart.value?.analysis?.events ?? [])
const visibleEvents = computed(() => events.value.slice(-200))
const features = computed(() => Object.entries(chart.value?.analysis?.features ?? {}))
const latestBar = computed(() => visibleBars.value.at(-1) ?? null)
const latestChange = computed(() => {
  const list = visibleBars.value
  if (list.length < 2 || !list[list.length - 2].close) return null
  return list[list.length - 1].close / list[list.length - 2].close - 1
})
const outlook = computed<VpaOutlook | null>(() => chart.value?.analysis?.outlook ?? null)
const scenarios = computed(() => (outlook.value?.scenarios ?? {}) as Record<string, Record<string, unknown>>)
const alerts = computed<VpaAlert[]>(() => {
  const items = outlook.value?.alerts?.items ?? []
  return [...items].sort((left, right) => {
    const observed = String(right.observed_on ?? '').localeCompare(String(left.observed_on ?? ''))
    if (observed !== 0) return observed
    const confirmed = String(right.confirmed_on ?? '').localeCompare(String(left.confirmed_on ?? ''))
    if (confirmed !== 0) return confirmed
    return String(right.alert_id ?? '').localeCompare(String(left.alert_id ?? ''))
  })
})
const alertSummary = computed(() => outlook.value?.alerts?.summary ?? {})
const probability = computed(() => outlook.value?.probability ?? null)
const forecasts = computed<Array<VpaHorizonForecast>>(() => {
  const source = outlook.value?.horizon_forecasts ?? {}
  return Object.values(source).sort((left, right) => left.horizon - right.horizon)
})
const patterns = computed(() => (outlook.value?.patterns ?? []) as Array<Record<string, unknown>>)
const multiTimeframe = computed(() => (outlook.value?.multi_timeframe ?? {}) as Record<string, unknown>)
const alignment = computed(() => String(multiTimeframe.value.alignment ?? 'unknown'))
const weeklyTrend = computed(() => String(multiTimeframe.value.weekly_trend ?? ''))

function alertTone(severity: string): 'danger' | 'warning' | 'info' {
  if (severity === 'critical') return 'danger'
  if (severity === 'warning') return 'warning'
  return 'info'
}

function probabilityText(value: unknown): string {
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? `${formatNumber(parsed * 100, 1)}%` : '—'
}

function alertDetailValue(alert: VpaAlert): string {
  return alertDetail(alert as unknown as Record<string, unknown>)
}
const chartMarkers = computed<ChartMarker[]>(() => {
  if (!showMarkers.value) return []
  const markers: ChartMarker[] = []
  for (const event of events.value) {
    const time = String(event.confirmed_on ?? event.observed_on ?? '')
    if (!/^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}.*)?$/.test(time)) continue
    const direction = String(event.direction ?? '')
    const status = String(event.status ?? '')
    if (direction === 'neutral' && status !== 'confirmed') continue
    markers.push({
      time,
      tone: direction === 'bearish' ? 'down' : direction === 'bullish' ? 'up' : 'flat',
    })
  }
  return markers.slice(-30)
})

async function boot(): Promise<void> {
  try {
    const payload = await getDefaults()
    defaults.value = payload
    const requestedSecurity = String(route.query.security ?? '')
    security.value = requestedSecurity || readLastSecurity() || payload.security_id
    start.value = String(route.query.start ?? payload.start_date)
    end.value = String(route.query.end ?? payload.end_date ?? '')
    mode.value = String(route.query.mode ?? payload.mode ?? 'retrospective_reconstruction')
    void loadRuns()
    void loadHot()
    void loadScans()
    await loadChart()
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

async function loadHot(): Promise<void> {
  hotLoading.value = true
  try {
    const payload = await getHotSecurities(10, 90)
    hot.value = payload.items ?? []
    hotError.value = null
  } catch (cause) {
    hot.value = []
    hotError.value = errorMessage(cause)
  } finally {
    hotLoading.value = false
  }
}

async function trackView(securityId: string): Promise<void> {
  try {
    await recordSecurityView(securityId)
    await loadHot()
  } catch {
    // View history must never block research loading; the hot card keeps its own error state.
  }
}

async function loadScans(): Promise<void> {
  scanLoading.value = true
  try {
    const [runs, latest] = await Promise.all([
      listScanRuns(1, scanTimeframe.value),
      listLatestScans(12, undefined, undefined, 'attention', scanTimeframe.value),
    ])
    scanRun.value = runs[0] ?? null
    scans.value = latest
    scanError.value = null
  } catch (cause) {
    scans.value = []
    scanError.value = errorMessage(cause)
  } finally {
    scanLoading.value = false
  }
}

function setScanTimeframe(value: 'day' | '60min'): void {
  if (scanTimeframe.value === value) return
  scanTimeframe.value = value
  scanRun.value = null
  scans.value = []
  void loadScans()
}

function onTimeframeChange(value: string | number | boolean | undefined): void {
  const next: 'day' | '60min' = value === '60min' ? '60min' : 'day'
  timeframe.value = next
  if (next === '60min' && mode.value === 'pit') mode.value = 'retrospective_reconstruction'
  if (next === '60min' && end.value) {
    const endDate = new Date(`${end.value}T00:00:00Z`)
    const floor = new Date(endDate)
    floor.setUTCDate(floor.getUTCDate() - 60)
    if (!start.value || new Date(`${start.value}T00:00:00Z`) < floor) {
      start.value = floor.toISOString().slice(0, 10)
    }
  }
  void loadChart()
}

async function triggerDailyScan(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      scanTimeframe.value === '60min'
        ? '将对全部已采集 60 分钟数据的证券运行小时线量价扫描，可能持续较长时间。确认提交？'
        : '将对全部已建立规范快照的证券运行日线量价扫描，可能持续较长时间。确认提交？',
      scanTimeframe.value === '60min' ? '提交全市场60分钟扫描' : '提交全市场日线扫描',
      { confirmButtonText: '提交', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  scanTriggering.value = true
  try {
    const receipt = await triggerScan({ timeframe: scanTimeframe.value })
    ElMessage.success(`${scanTimeframe.value === 'day' ? '日线' : '60分钟'}扫描已提交：${receipt.run_id.slice(0, 8)}`)
    await loadScans()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    scanTriggering.value = false
  }
}

function selectSecurity(securityId: string): void {
  if (!securityId || securityId === security.value) return
  security.value = securityId
  void loadChart()
}


async function loadChart(): Promise<void> {
  if (!security.value.trim()) return
  const request: VpaRequest = {
    security_id: security.value.trim(), start_date: start.value,
    end_date: end.value || undefined, mode: mode.value, timeframe: timeframe.value,
  }
  lastChartRequest.value = request
  const sequence = ++chartSeq
  chartAbort?.abort()
  chartAbort = new AbortController()
  loading.value = true
  analysisLoading.value = false
  error.value = null
  analysisError.value = null
  try {
    const payload = await getChartBars(request, chartAbort.signal)
    if (sequence !== chartSeq) return
    if (!payload.bars?.length) throw new Error(payload.error || '行情不可用；请确认日期在快照覆盖范围内')
    chart.value = { ...payload, analysis: undefined, analysis_status: 'deferred' }
    cursor.value = payload.bars.length - 1
    writeLastSecurity(payload.security_id)
    loading.value = false
    analysisLoading.value = true
    void trackView(payload.security_id)
    void loadAnalysis(request, sequence)
  } catch (cause) {
    if (sequence !== chartSeq) return
    error.value = errorMessage(cause)
    chart.value = null
    loading.value = false
    analysisLoading.value = false
  }
}

async function loadAnalysis(request: VpaRequest, sequence: number): Promise<void> {
  try {
    const result = await getChartAnalysis(request, chartAbort?.signal)
    if (sequence !== chartSeq) return
    if (chart.value) {
      chart.value = { ...chart.value, analysis: result.analysis, analysis_status: 'ready' }
    }
    analysisError.value = null
  } catch (cause) {
    if (sequence !== chartSeq) return
    analysisError.value = errorMessage(cause)
  } finally {
    if (sequence === chartSeq) analysisLoading.value = false
  }
}

function retryAnalysis(): void {
  const request = lastChartRequest.value
  if (!request || analysisLoading.value) return
  analysisLoading.value = true
  analysisError.value = null
  void loadAnalysis(request, chartSeq)
}

async function loadRuns(): Promise<void> {
  try {
    runs.value = (await listRuns()).slice(0, 6)
  } catch {
    runs.value = []
  }
}

function directionClass(value: unknown): string {
  if (value === 'bullish') return 'up'
  if (value === 'bearish') return 'down'
  return 'flat'
}

function eventTime(value: unknown): string {
  const text = String(value ?? '')
  if (!text) return '—'
  return timeframe.value === '60min' ? text.replace('T', ' ').slice(0, 16) : text.slice(0, 10)
}

function runSecurityLabel(run: VpaRun): string {
  return String(run.security_id ?? run.request?.security_id ?? '—')
}

function runKindLabel(run: VpaRun): string {
  const value = String(run.kind ?? run.request?.kind ?? '—')
  return ({ analyze: '分析', replay: '回放', backtest: '回测' } as Record<string, string>)[value] ?? value
}

function runTimeframeLabel(run: VpaRun): '日线' | '60分钟' {
  const value = run.timeframe ?? run.request?.timeframe
  return value === '60min' ? '60分钟' : '日线'
}

const barDateLabel = computed(() => {
  const value = String(latestBar.value?.date ?? '')
  if (!value) return '—'
  return timeframe.value === '60min' ? value.replace('T', ' ').slice(0, 16) : value
})

function eventVolume(event: VpaEvent): number | null {
  const evidence = event.evidence as Record<string, unknown> | undefined
  const value = evidence?.relative_volume
  return typeof value === 'number' ? value : null
}

async function loadRunRows(runId: string): Promise<void> {
  runLoading.value = true
  try {
    const [trades, events] = await Promise.all([
      getRunRows(runId, 'trades'), getRunRows(runId, 'events'),
    ])
    runTrades.value = trades
    runEvents.value = events
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    runLoading.value = false
  }
}

function schedulePoll(runId: string): void {
  if (runTimer) window.clearTimeout(runTimer)
  runTimer = window.setTimeout(async () => {
    try {
      const run = await getRun(runId)
      activeRun.value = run
      if (!['queued', 'running', 'saving'].includes(run.status)) {
        await loadRunRows(runId)
        await loadRuns()
        return
      }
    } catch {
      // keep polling until the run reaches a terminal state or the page closes
    }
    schedulePoll(runId)
  }, 1200)
}

async function submit(kind: 'analyze' | 'replay' | 'backtest',
                      backtest?: VpaBacktestRequest): Promise<void> {
  if (!chart.value) {
    ElMessage.warning('请先加载行情。')
    return
  }
  if (timeframe.value === '60min' && kind !== 'analyze') {
    ElMessage.warning('60分钟级别仅支持事件分析；回放/回测请切换到日线。')
    return
  }
  submitting.value = true
  try {
    const payload: Record<string, unknown> = {
      security_id: security.value.trim(), start_date: start.value,
      end_date: end.value || undefined, mode: mode.value, timeframe: timeframe.value,
      kind, request_id: crypto.randomUUID(),
    }
    if (kind === 'analyze' && timeframe.value === 'day') payload.cursor_date = bars.value.at(-1)?.date
    if (kind === 'backtest' && backtest) Object.assign(payload, backtest)
    const run = await submitRun(payload)
    activeRun.value = run
    runTrades.value = []
    runEvents.value = []
    ElMessage.success('研究运行已提交。')
    await loadRuns()
    schedulePoll(run.run_id)
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    submitting.value = false
  }
}

async function openRun(run: VpaRun): Promise<void> {
  activeRun.value = run
  runTrades.value = []
  runEvents.value = []
  if (['queued', 'running', 'saving'].includes(run.status)) {
    schedulePoll(run.run_id)
  } else {
    await loadRunRows(run.run_id)
  }
}

function togglePlay(): void {
  if (playing.value) {
    if (playTimer) window.clearInterval(playTimer)
    playTimer = null
    playing.value = false
    return
  }
  if (!bars.value.length) return
  if (cursor.value >= bars.value.length - 1) cursor.value = 0
  playing.value = true
  playTimer = window.setInterval(() => {
    if (cursor.value >= bars.value.length - 1) {
      if (playTimer) window.clearInterval(playTimer)
      playTimer = null
      playing.value = false
      return
    }
    cursor.value += 1
  }, 400)
}

onMounted(() => {
  void boot()
  pollTimer = window.setInterval(() => { void loadRuns() }, 15000)
  scanTimer = window.setInterval(() => { void loadScans() }, 60000)
})
onBeforeUnmount(() => {
  chartAbort?.abort()
  if (playTimer) window.clearInterval(playTimer)
  if (pollTimer) window.clearInterval(pollTimer)
  if (scanTimer) window.clearInterval(scanTimer)
})
</script>

<template>
  <div class="page">
    <div class="spread">
      <div>
        <span class="eyebrow">VPA RESEARCH · 量价研究</span>
        <h1>VPA 量价研究</h1>
        <div v-if="security" class="row identity-row">
          <SecurityTag :security-id="security" :name="securityName" />
          <span class="muted">{{ marketLabel }} · {{ chart?.security_source || '数据源待加载' }}</span>
        </div>
        <p class="muted">
          {{ defaults?.parameters.version || '—' }} · 只读行情与显式快照；回放为本地逐根浏览，不是收益预测。
        </p>
      </div>
      <div class="row">
        <el-tag v-if="chart?.historical_pit_verified" type="success" effect="plain" size="small">PIT 已核验</el-tag>
        <el-tag v-else type="warning" effect="plain" size="small">PIT 未核验</el-tag>
        <el-button size="small" :loading="loading" @click="loadChart">刷新行情</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />

    <el-alert v-if="chart?.coverage === 'partial'" type="warning" :closable="false" show-icon
              :title="`前复权快照覆盖 ${chart.snapshot_coverage?.start ?? '—'} → ${chart.snapshot_coverage?.end ?? '—'}`"
              :description="coverageDescription" />

    <section class="panel">
      <div class="panel-body vpa-form">
        <label class="field">
          <span class="eyebrow">证券</span>
          <SecuritySearch v-model="security" format="colon" width="200px"
                          placeholder="SH:600000 / SZ:000001"
                          @select="picked => selectSecurity(picked.securityId)"
                          @enter="() => void loadChart()" />
        </label>
        <label class="field">
          <span class="eyebrow">开始日期</span>
          <el-date-picker v-model="start" type="date" value-format="YYYY-MM-DD" size="small" style="width: 140px" />
        </label>
        <label class="field">
          <span class="eyebrow">结束日期</span>
          <el-date-picker v-model="end" type="date" value-format="YYYY-MM-DD" size="small" style="width: 140px" />
        </label>
        <label class="field">
          <span class="eyebrow">模式</span>
          <el-select v-model="mode" size="small" style="width: 150px">
            <el-option label="历史重建研究" value="retrospective_reconstruction" />
            <el-option label="严格 PIT 验证" value="pit" :disabled="timeframe === '60min'" />
          </el-select>
        </label>
        <label class="field">
          <span class="eyebrow">级别</span>
          <el-radio-group v-model="timeframe" size="small" @change="onTimeframeChange">
            <el-radio-button value="day">日线</el-radio-button>
            <el-radio-button value="60min">60分钟</el-radio-button>
          </el-radio-group>
        </label>
        <el-button size="small" type="primary" :loading="loading" @click="loadChart">加载行情</el-button>
        <el-button size="small" :loading="submitting" :disabled="!chart"
                   @click="submit('analyze')">分析当前{{ timeframe === 'day' ? '日线' : '60分钟' }}</el-button>
        <el-button size="small" :loading="submitting" :disabled="!chart || timeframe === '60min'"
                   @click="submit('replay')">提交回放</el-button>
      </div>
      <p v-if="timeframe === '60min'" class="muted coverage-hint">
        60分钟级别使用已采集的 60 分钟 bar，并按交易日的前复权因子调整价格；不做日线概率预测。
      </p>
      <p class="muted coverage-hint">
        前复权快照按采集任务窗口保存；请求超出覆盖范围时会返回明确错误，不会静默换源。可用查询参数
        <code>?security=SH:600000&start=2020-01-02&end=2026-10-30</code> 直接打开可用区间。
      </p>
    </section>

    <div class="grid grid-4">
      <StatCard label="最新收盘" :value="formatNumber(latestBar?.close, 2)" :hint="barDateLabel" tone="primary" />
      <StatCard label="逐根涨跌" :value="formatPercent(latestChange)"
                :tone="changeClass(latestChange) === 'up' ? 'up' : 'down'" hint="本地回放游标" />
      <StatCard label="量价事件" :value="analysisLoading ? '…' : formatNumber(events.length, 0)"
                :hint="analysisLoading ? '分析计算中' : analysisError ? '分析未加载' : 'analysis.events'" tone="info" />
      <StatCard label="快照" :value="chart?.snapshot_id?.slice(0, 8) || '—'"
                :hint="chart?.available_at ? `可得 ${formatDate(chart.available_at)}` : ''" />
    </div>

    <div v-if="analysisLoading" class="analysis-state muted">
      <span class="dot live" />
      <span>量价分析计算中；K 线已可查看，分析完成后面板会自动更新。</span>
    </div>
    <div v-else-if="analysisError" class="analysis-state error">
      <span>分析未加载：{{ analysisError }}</span>
      <el-button size="small" text type="primary" @click="retryAnalysis">重试分析</el-button>
    </div>

    <HotSecuritiesCard :items="hot" :loading="hotLoading" :error="hotError"
                       :active-security="security" :window-days="90" @select="selectSecurity" />

    <DailyScanCard :run="scanRun" :scans="scans" :loading="scanLoading" :error="scanError"
                   :triggering="scanTriggering" :active-security="security"
                   :timeframe="scanTimeframe"
                   @select="selectSecurity" @trigger="triggerDailyScan"
                   @timeframe-change="setScanTimeframe" />

    <div class="grid grid-2-1">
      <PanelCard title="量价图谱" :subtitle="securityName || '名称未采集'" :loading="loading" :empty="!chartBars.length"
                 empty-text="加载证券后显示 K 线" @retry="loadChart">
        <template #extra>
          <SecurityTag :security-id="security" :name="securityName" />
        </template>
        <KlineChart :bars="chartBars" :height="420" advanced :markers="chartMarkers"
                    indicator-key="vpa"
                    :time-mode="timeframe === '60min' ? 'datetime' : 'date'"
                    :volume-unit="timeframe === '60min' ? '股' : '百股手'"
                    :viewport-key="`${security}|${timeframe}|${start}|${end}|${chart?.snapshot_id ?? ''}`" />
        <div class="marker-bar">
          <span class="eyebrow">事件标记</span>
          <el-switch v-model="showMarkers" size="small" />
          <span class="muted marker-legend">
            <span class="legend-up">▲ 多头</span>
            <span class="legend-down">▼ 空头</span>
            <span class="legend-flat">● 中性/确认</span>
            <span>仅显示方向性事件与已确认事件，完整列表见下方。</span>
          </span>
        </div>
        <div class="replay-bar">
          <span class="eyebrow">历史逐根回放</span>
          <el-button size="small" @click="togglePlay">{{ playing ? '暂停' : '播放' }}</el-button>
          <el-button size="small" :disabled="cursor <= 0" @click="cursor = Math.max(0, cursor - 1)">上一根</el-button>
          <el-button size="small" :disabled="cursor >= bars.length - 1" @click="cursor = Math.min(bars.length - 1, cursor + 1)">下一根</el-button>
          <el-slider v-model="cursor" :min="0" :max="Math.max(bars.length - 1, 0)" :show-tooltip="false"
                     class="replay-slider" />
          <span class="mono muted">{{ barDateLabel }} · {{ cursor + 1 }}/{{ bars.length }}</span>
        </div>
      </PanelCard>

      <div class="right-stack">
        <PanelCard title="证券基础信息" :subtitle="securityName || '名称未采集'">
          <div class="info-grid">
            <div class="info-item">
              <span class="eyebrow">证券</span>
              <SecurityTag :security-id="security" :name="securityName" />
            </div>
            <div class="info-item"><span class="eyebrow">市场</span><strong>{{ marketLabel }}</strong></div>
            <div class="info-item"><span class="eyebrow">数据源</span><strong>{{ chart?.security_source || '—' }}</strong></div>
            <div class="info-item">
              <span class="eyebrow">{{ timeframe === '60min' ? '最新60分钟' : '最新原始行情' }}</span>
              <strong class="mono">{{ formatPrice(latestRaw?.close) }}</strong>
              <span class="muted">{{ latestRaw?.date || '—' }}</span>
            </div>
            <div class="info-item">
              <span class="eyebrow">原始行情涨跌</span>
              <strong :class="changeClass(latestRaw?.change_pct)">{{ formatPercent(latestRaw?.change_pct) }}</strong>
              <span class="muted">对比上一交易日</span>
            </div>
            <div class="info-item">
              <span class="eyebrow">前复权图截止</span>
              <strong class="mono">{{ chart?.snapshot_coverage?.end || '—' }}</strong>
              <span class="muted">{{ coverageLabel }}</span>
            </div>
            <div class="info-item">
              <span class="eyebrow">快照区间</span>
              <strong class="mono">{{ chart?.snapshot_coverage?.start || '—' }} → {{ chart?.snapshot_coverage?.end || '—' }}</strong>
            </div>
            <div class="info-item"><span class="eyebrow">价格口径</span><strong>{{ timeframe === '60min' ? '60分钟 · 按交易日复权因子' : '前复权（锚点=区间末日）' }}</strong></div>
          </div>
          <p v-if="freshnessGap && timeframe === 'day'" class="muted info-note">
            原始行情已到 {{ freshnessGap.rawDate }}；前复权快照只到 {{ freshnessGap.snapshotDate || '—' }}。
            这是两套数据口径的差异，不是页面过滤。
          </p>
          <p class="info-note muted">单位：价格 CNY · 成交量 {{ timeframe === '60min' ? '股' : '100 股/手' }} · 金额 CNY。行业、上市日期、流通股本、市盈率/市净率当前未采集，不展示猜测值。</p>
        </PanelCard>

        <PanelCard title="趋势与情景" subtitle="analysis.outlook">
        <el-alert v-if="timeframe === '60min'" type="info" :closable="false" show-icon
                  title="60分钟级别只输出 bar 级量价事件与结构，不输出日线概率/回测。"
                  class="info-note" />
        <div v-if="outlook" class="trend">
          <div class="trend-grid">
            <div class="trend-item"><span class="eyebrow">走势倾向</span><strong>{{ label(biasLabels, outlook.bias) }}</strong></div>
            <div class="trend-item"><span class="eyebrow">阶段假设</span><strong>{{ label(stageLabels, outlook.stage_hypothesis) }}</strong></div>
            <div class="trend-item"><span class="eyebrow">证据强度</span><strong>{{ label(strengthLabels, outlook.evidence_strength) }}</strong></div>
            <div class="trend-item"><span class="eyebrow">多周期校验</span><strong>{{ label(alignmentLabels, alignment) }}</strong>
              <span class="muted mono">周线 {{ label(biasLabels, weeklyTrend) }}</span></div>
          </div>
          <div v-if="patterns.length" class="pattern-row">
            <span class="eyebrow">价格形态</span>
            <el-tag v-for="(pattern, index) in patterns" :key="index" size="small" effect="plain"
                    :type="pattern.direction === 'bullish' ? 'danger' : pattern.direction === 'bearish' ? 'success' : 'info'">
              {{ label(patternLabels, pattern.name) }} ·
              {{ label(patternDirectionLabels, pattern.direction) }} · {{ pattern.touches }} 次
            </el-tag>
          </div>
          <div v-for="(scenario, key) in scenarios" :key="key" class="scenario-row">
            <div class="row">
              <span class="eyebrow">{{ label(scenarioLabels, key) }}</span>
              <StatusTag :status="String(scenario.status ?? 'unavailable')"
                         :label="label(scenarioStatusLabels, scenario.status, '不可用')" />
            </div>
            <span class="mono outlook-value">{{ scenarioDetail(scenario) }}</span>
          </div>
          <div v-if="probability" class="probability-strip">
            <span class="eyebrow">当前信号 {{ probability.horizon }} 日</span>
            <strong :class="probability.direction === 'up' ? 'up' : 'down'">
              {{ label(directionLabels, probability.direction) }} {{ probabilityText(probability.up_probability) }}
            </strong>
            <el-tag size="small" effect="plain"
                    :type="probability.predictive_status === 'validated_out_of_sample' ? 'success' : 'info'">
              {{ label(predictiveStatusLabels, probability.predictive_status) }} ·
              {{ label(evidenceGradeLabels, probability.evidence_grade) }}
            </el-tag>
            <span class="muted mono">
              下跌 {{ probabilityText(probability.down_probability) }} · 样本 {{ probability.sample_size }} ·
              {{ label(forecastModelLabels, probability.model) }} · {{ label(forecastBasisLabels, probability.basis) }}
              <template v-if="probability.oos_skill !== null && probability.oos_skill !== undefined">
                · 样本外技能 {{ formatPercent(probability.oos_skill) }}
              </template>
            </span>
          </div>
          <div class="horizon">
            <span class="eyebrow">评估周期</span>
            <span class="mono">{{ (outlook.evaluation_horizons as number[] | undefined)?.join(' / ') ?? '—' }} 个交易日</span>
            <span class="eyebrow">概率来源</span>
            <span class="mono">{{ label(validationLabels, outlook.validation_status) }}</span>
          </div>
        </div>
        <el-empty v-else description="当前没有走势情景输出" :image-size="52" />
        </PanelCard>
      </div>
    </div>

    <div class="grid grid-2">
      <PanelCard title="事件提醒" :subtitle="`重要 ${alertSummary.critical ?? 0} · 警示 ${alertSummary.warning ?? 0} · 提示 ${alertSummary.info ?? 0}`"
                 :empty="!alerts.length" empty-text="当前快照没有近期提醒">
        <div class="alert-list">
          <div v-for="alert in alerts" :key="alert.alert_id" class="alert-row">
            <div class="row alert-head">
              <el-tag size="small" :type="alertTone(alert.severity)" effect="plain">
                {{ label(alertSeverityLabels, alert.severity) }}
              </el-tag>
              <span class="mono muted">{{ eventTime(alert.observed_on) }}</span>
              <span class="mono" :class="directionClass(alert.direction)">{{ label(directionLabels, alert.direction) }}</span>
              <span class="alert-kind">{{ label(eventKindLabels, alert.kind) }}</span>
            </div>
            <p class="alert-message">{{ alert.message }}</p>
            <p class="mono muted alert-detail">{{ alertDetailValue(alert) }}</p>
            <p v-if="alert.action" class="muted alert-action">{{ alert.action }}</p>
          </div>
        </div>
      </PanelCard>

      <PanelCard title="后续涨跌概率" subtitle="样本内经验频率，不是样本外校准预测">
        <div v-if="forecasts.length" class="scroll-x">
          <table class="quant-table">
            <thead>
              <tr><th>周期</th><th>上涨</th><th>下跌</th><th>样本</th><th>95%区间</th><th>均值</th><th>基准</th><th>样本外技能</th><th>模型</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in forecasts" :key="item.horizon">
                <td class="mono">{{ item.horizon }} 日</td>
                <td class="mono up">{{ probabilityText(item.up_probability) }}</td>
                <td class="mono down">{{ probabilityText(item.down_probability) }}</td>
                <td class="mono">{{ item.sample_size }}</td>
                <td class="mono muted">
                  {{ item.up_interval_95 ? `${probabilityText(item.up_interval_95[0])}–${probabilityText(item.up_interval_95[1])}` : '—' }}
                </td>
                <td class="mono" :class="changeClass(item.mean_return)">{{ formatPercent(item.mean_return) }}</td>
                <td class="mono muted">{{ probabilityText(item.base_up_probability) }}</td>
                <td class="mono" :class="changeClass(item.oos?.brier_skill_score)">
                  {{ item.oos?.brier_skill_score === undefined ? '—' : formatPercent(item.oos.brier_skill_score) }}
                  <span class="muted"> / n={{ item.oos?.sample_size ?? 0 }} / t={{ formatNumber(item.oos?.brier_skill_t, 2) }}</span>
                </td>
                <td class="mono muted">
                  {{ label(forecastModelLabels, item.selected_model) }}<br>
                  <span class="muted">{{ label(predictiveStatusLabels, item.predictive_status) }} ·
                    {{ label(evidenceGradeLabels, item.evidence_grade) }}</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p class="muted probability-note">
            口径：同类/同向历史事件在未来 N 个交易日收盘的涨跌频率；仅使用决策日及以前已经走完的样本。
            小样本区间很宽时不应视为方向判断，也不构成收益承诺。
          </p>
        </div>
        <el-empty v-else :description="timeframe === '60min' ? '60分钟级别只输出事件，不输出概率预测' : '历史样本不足，未伪造概率'" :image-size="52" />
      </PanelCard>
    </div>

    <div class="grid grid-2">
      <PanelCard title="量价事件" :subtitle="`显示最近 ${visibleEvents.length} / 共 ${events.length} 条`"
                 :empty="!events.length" empty-text="当前快照没有事件" flush>
        <div class="scroll-x event-scroll">
          <table class="quant-table">
            <thead><tr><th>{{ timeframe === '60min' ? '观察时间' : '观察日' }}</th><th>类型</th><th>方向</th><th>状态</th><th>量比</th><th>确认时间</th></tr></thead>
            <tbody>
              <tr v-for="(event, index) in visibleEvents" :key="`${event.event_id}-${index}`">
                <td class="mono">{{ eventTime(event.observed_on) }}</td>
                <td>{{ label(eventKindLabels, event.kind) }}</td>
                <td><span :class="directionClass(event.direction)">{{ label(directionLabels, event.direction) }}</span></td>
                <td>{{ label(eventStatusLabels, event.status) }}</td>
                <td class="mono">{{ formatNumber(eventVolume(event), 3) }}</td>
                <td class="mono muted">{{ eventTime(event.confirmed_on) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </PanelCard>

      <PanelCard title="特征" subtitle="analysis.features">
        <div v-if="features.length" class="feature-list feature-scroll">
          <div v-for="[key, value] in features" :key="key" class="feature-row">
            <span class="muted">{{ label(featureLabels, key) }}</span>
            <span class="mono outlook-value">{{ typeof value === 'number' ? formatNumber(value, 4) : String(value) }}</span>
          </div>
        </div>
        <el-empty v-else description="暂无特征输出" :image-size="52" />
      </PanelCard>
    </div>

    <PanelCard title="单股资金回测" subtitle="显式费率与研究近似" :empty="!defaults"
               empty-text="等待服务配置">
      <BacktestForm :defaults="defaults" :disabled="!chart || submitting"
                    @submit="payload => submit('backtest', payload)" />
    </PanelCard>

    <PanelCard title="运行结果" :subtitle="activeRun ? runKindLabel(activeRun) : '未选择'" :loading="runLoading">
      <RunResult :run="activeRun" :trades="runTrades" :events="runEvents" />
    </PanelCard>

    <PanelCard title="研究运行" :subtitle="`最近 ${runs.length} 条`" :empty="!runs.length"
               empty-text="尚未提交研究运行" flush>
      <div class="scroll-x">
        <table class="quant-table">
          <thead><tr><th>运行</th><th>证券</th><th>类型</th><th>状态</th><th>进度</th><th>创建时间</th></tr></thead>
          <tbody>
            <tr v-for="run in runs" :key="run.run_id" class="clickable" @click="openRun(run)">
              <td class="mono">{{ run.run_id.slice(0, 8) }}</td>
              <td class="mono">{{ runSecurityLabel(run) }}</td>
              <td>{{ runKindLabel(run) }}<span class="muted"> · {{ runTimeframeLabel(run) }}</span></td>
              <td><StatusTag :status="run.status" /></td>
              <td class="mono muted">{{ run.processed ?? 0 }} / {{ run.total ?? '—' }}</td>
              <td class="mono muted">{{ formatDate(run.created_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>
  </div>
</template>

<style scoped>
.clickable {
  cursor: pointer;
}

.page h1 {
  margin: 6px 0 4px;
  font-size: 24px;
}

.page p {
  margin: 0;
  font-size: 12px;
}

.vpa-form {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
}

.coverage-hint {
  margin: 10px 0 0;
  font-size: 11px;
}

.analysis-state {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 8px 0 0;
  padding: 7px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--color-info-soft);
  font-size: 11px;
}

.analysis-state.error {
  background: var(--color-up-soft);
  color: var(--color-up);
}

.identity-row {
  margin: 2px 0 6px;
}

.right-stack {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-width: 0;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  min-width: 0;
}

.info-item strong {
  font-size: 13px;
  overflow-wrap: anywhere;
}

.info-note {
  margin: 8px 0 0;
  font-size: 11px;
  line-height: 1.5;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.suggestion-name {
  margin-left: 8px;
  font-size: 11px;
}

.marker-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 8px;
}

.marker-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
}

.legend-up {
  color: var(--color-up);
}

.legend-down {
  color: var(--color-down);
}

.legend-flat {
  color: var(--color-flat);
}

.replay-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border-color);
  flex-wrap: wrap;
}

.replay-slider {
  flex: 1;
  min-width: 140px;
}

.event-scroll {
  max-height: 360px;
  overflow: auto;
}

.feature-scroll {
  max-height: 360px;
  overflow: auto;
}

.trend {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.trend-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.trend-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 9px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}

.trend-item strong {
  font-size: 13px;
  overflow-wrap: anywhere;
}

.scenario-row {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: rgba(255, 255, 255, 0.02);
}

.horizon {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px solid var(--border-color);
  font-size: 11px;
}

.pattern-row,
.probability-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: rgba(255, 255, 255, 0.02);
  font-size: 11px;
}

.alert-list {
  display: flex;
  flex-direction: column;
  max-height: 460px;
  overflow: auto;
}

.alert-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 10px 2px;
  border-bottom: 1px solid var(--border-color);
}

.alert-row:last-child {
  border-bottom: 0;
}

.alert-head {
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
}

.alert-kind {
  font-size: 12px;
  font-weight: 600;
}

.alert-message {
  margin: 0;
  font-size: 12px;
  line-height: 1.55;
}

.alert-detail,
.alert-action {
  margin: 0;
  font-size: 11px;
}

.probability-note {
  margin: 8px 0 0;
  font-size: 11px;
  line-height: 1.5;
}

.outlook,
.feature-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.outlook-row,
.feature-row {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  min-width: 0;
}

.outlook-value {
  font-size: 11px;
  color: var(--text-primary);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  max-width: 100%;
}

.outlook-row:nth-child(odd),
.feature-row:nth-child(odd) {
  background: rgba(255, 255, 255, 0.02);
}

@media (max-width: 640px) {
  .clickable {
  cursor: pointer;
}

  .page h1 {
    font-size: 20px;
  }

  .info-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
