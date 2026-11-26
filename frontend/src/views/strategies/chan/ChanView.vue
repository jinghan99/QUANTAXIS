<script setup lang="ts">
/**
 * 缠论结构页：单主图（级别可切）+ 可选叠加更高级别中枢 + 信号榜/自选/持仓快捷切换。
 *
 * 数据契约：
 * - `/chan/chart` 按 freq 返回该级别结构（D 直读、W/M 向上聚合、60m 读 stock_min）；
 * - 主图只画一个级别，更高级别只贡献中枢（虚线叠加），避免四图重复；
 * - `/chan/hot` 服务端解析股票池；`/chan/watchlist` 为用户自选；
 * - 持仓只读自 `/desk/accounts`，不在此页下单。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import ChanChart from '../../../components/strategies/chan/ChanChart.vue'
import ChanInsightPanels from '../../../components/strategies/chan/ChanInsightPanels.vue'
import ChanScoreCard from '../../../components/strategies/chan/ChanScoreCard.vue'
import HotSecuritiesCard from '../../../components/strategies/chan/HotSecuritiesCard.vue'
import VpaHotCard from '../../../components/strategies/chan/VpaHotCard.vue'
import SignalRankCard from '../../../components/strategies/chan/SignalRankCard.vue'
import SecurityDrawer from '../../../components/strategies/chan/SecurityDrawer.vue'
import SecurityDetailBar from '../../../components/strategies/chan/SecurityDetailBar.vue'
import { HIGHER_LEVEL, ZONE_OVERLAY_COLORS } from '../../../components/strategies/chan/chanZones'
import { clipByEnd, clipSignals } from '../../../components/strategies/chan/replayClip'
import {
  CHAN_FREQS, addChanWatch, getChanAccountOps, getChanChart, getChanCoverage,
  getChanHot, getChanInsight, getChanRank, getChanReplay, getChanScore,
  getChanTable, getChanWatchlist, normalizeSecurityId, removeChanWatch,
  type ChanAccountOverlay, type ChanAccountOp, type ChanChart as ChanChartData,
  type ChanScore,
  type ChanFreq, type ChanHot, type ChanInsight, type ChanRank,
  type ChanReplay, type ChanTable, type ChanWatchItem,
} from '../../../api/strategies/chan'
import { getDeskAccount, listDeskAccounts, type DeskPosition } from '../../../api/accounts'
import { resolveSecurityName } from '../../../api/market'
import SecuritySearch from '../../../shared/components/SecuritySearch.vue'
import ChanToolbox from '../../../components/strategies/chan/ChanToolbox.vue'
import {
  CHAN_PREF_KEY, parseChanPreferences, serializeChanPreferences,
  type ChanIndicatorPreferences,
} from '../../../components/strategies/chan/chanIndicatorCatalog'
import { rememberRecent } from '../../../shared/utils/recentSecurities'
import { buildBackfillRequests, splitWindows } from '../../../shared/utils/collectionWindows'
import { getHotSecurities, type VpaHotSecurity } from '../../../api/strategies/vpa'
import {
  createCollectionTask, getCollectionTask, type CollectionPeriod,
} from '../../../api/collection'
import { errorMessage } from '../../../shared/api/client'
import { formatNumber, formatPrice } from '../../../shared/utils/format'

const OVERLAY_LABEL: Record<string, string> = { D: '日线', W: '周线', M: '月线' }

const LAST_KEY = 'chan.lastSecurity'
const remembered = (() => {
  try {
    const raw = localStorage.getItem(LAST_KEY) || ''
    return /^(SH|SZ|BJ)\d{6}$/.test(raw) ? raw : ''
  } catch {
    return ''
  }
})()

const symbol = ref(remembered || 'SH600000')
const route = useRoute()
// 从信号消息跳转时带 ?security=SH:600018；无参数时沿用上次浏览的证券。
const requestedSecurity = normalizeSecurityId(String(route.query.security ?? ''))
if (requestedSecurity) symbol.value = requestedSecurity
watch(() => route.query.security, value => {
  const next = normalizeSecurityId(String(value ?? ''))
  if (next && next !== symbol.value) symbol.value = next
})
const start = ref('2025-01-01')
const end = ref(localDay(new Date()))
const basis = ref<'xd' | 'bi'>('bi')
const chartLevel = ref<ChanFreq>('D')
const overlayLevels = ref<ChanFreq[]>(['W'])

const loading = ref(false)
const error = ref<string | null>(null)
const chartData = ref<ChanChartData | null>(null)
const overlayData = ref<Partial<Record<ChanFreq, ChanChartData>>>({})
const overlayErrors = ref<Partial<Record<ChanFreq, string>>>({})
const insight = ref<ChanInsight | null>(null)
const score = ref<ChanScore | null>(null)
const scoreLoading = ref(false)
const scoreError = ref<string | null>(null)
const backfilling = ref(false)

const TERMINAL_TASK = new Set(['succeeded', 'partial', 'failed', 'cancelled', 'interrupted'])

async function waitCollectionTask(taskId: string, timeoutMs = 30 * 1000): Promise<any> {
  const startedAt = Date.now()
  let task: any = null
  while (Date.now() - startedAt < timeoutMs) {
    task = await getCollectionTask(taskId)
    if (TERMINAL_TASK.has(String(task?.status))) return task
    await new Promise(resolve => setTimeout(resolve, 3000))
  }
  return task
}

async function submitBackfill(security: string, period: CollectionPeriod, start: string): Promise<any> {
  const end = refreshEndDate(period)
  const windows = splitWindows(start, end)
  const requests = buildBackfillRequests(security, period as 'day' | '60min', windows)
  const results: any[] = []
  for (const body of requests) {
    let task
    try {
      task = await createCollectionTask(body)
    } catch (exc) {
      // 未收盘日线可能被后端 400：退一个交易日再试一次（窗口长度问题已在切段时避免）
      const fallback = localDay(previousTradingDay(new Date(`${body.end_date}T00:00:00`)))
      task = await createCollectionTask({ ...body, end_date: fallback })
    }
    results.push(await waitCollectionTask(task.task_id))
  }
  const succeeded = results.reduce((sum, item) => sum + Number(item?.succeeded ?? 0), 0)
  const failed = results.reduce((sum, item) => sum + Number(item?.failed ?? 0), 0)
  const status = results.every(item => TERMINAL_TASK.has(String(item?.status)))
    ? (failed > 0 ? 'partial' : 'succeeded')
    : (results[results.length - 1]?.status ?? 'unknown')
  return { status, succeeded, failed, tasks: results.map(item => item?.task_id) }
}

async function backfillData(): Promise<void> {
  if (backfilling.value) return
  const security = activeSecurity.value
  let coverage
  try {
    coverage = await getChanCoverage({ symbol: security })
  } catch (exc) {
    ElMessage.error(`覆盖查询失败：${errorMessage(exc)}`)
    return
  }
  const daily = coverage.daily
  const minute = coverage.minute60 as { first?: string | null; last?: string | null; count?: number }
  const detail = [
    `日线：${daily.first || '无'} ~ ${daily.last || '无'}（${daily.count} 根）`,
    `60 分钟：${minute.first || '无'} ~ ${minute.last || '无'}（${minute.count ?? 0} 根）`,
    '',
    '将向共享行情库（192.168.1.35）写入：',
    '· 日线 2015-01-01 起（增量）',
    '· 60 分钟 2024-01-01 起（源支持范围）',
    '单标的、增量写入；完成后自动重新评分。是否继续？',
  ].join('\n')
  try {
    await ElMessageBox.confirm(detail, '补齐数据', {
      type: 'warning', confirmButtonText: '开始补齐', cancelButtonText: '取消',
    })
  } catch {
    return
  }
  backfilling.value = true
  const lines: string[] = []
  let minuteTask: any = null
  try {
    const dayTask = await submitBackfill(security, 'day', '2015-01-01')
    lines.push(`日线：${dayTask?.status ?? 'unknown'}（成功 ${dayTask?.succeeded ?? 0}）`)
    try {
      minuteTask = await submitBackfill(security, '60min', '2024-01-01')
      lines.push(`60 分钟：${minuteTask?.status ?? 'unknown'}（成功 ${minuteTask?.succeeded ?? 0}）`)
    } catch (exc) {
      lines.push(`60 分钟：失败（${errorMessage(exc)}）`)
    }
    const pending = [dayTask, minuteTask].filter(
      item => item && ['queued', 'running'].includes(String(item.status)),
    )
    if (pending.length) {
      ElMessage.info(
        `${lines.join('；')}。采集仍在后台排队/执行，完成后重新打开本页或点“刷新”即可看到新数据`,
      )
    } else {
      const failed = lines.some(line => !line.includes('succeeded') && !line.includes('成功'))
      ElMessage[failed ? 'warning' : 'success'](lines.join('；'))
    }
    await load()
  } catch (exc) {
    ElMessage.error(`补齐数据失败：${errorMessage(exc)}`)
  } finally {
    backfilling.value = false
  }
}

const scoreSeq = ref(0)
const insightSeq = ref(0)
const insightLoading = ref(false)
const insightError = ref<string | null>(null)

const tableOpen = ref(true)
const tableLoading = ref(false)
const tableError = ref<string | null>(null)
const table = ref<ChanTable | null>(null)

const vpaHot = ref<VpaHotSecurity[]>([])
const vpaHotLoading = ref(false)
const vpaHotError = ref<string | null>(null)

const hot = ref<ChanHot | null>(null)
const rank = ref<ChanRank | null>(null)
const rankLoading = ref(false)
const rankError = ref<string | null>(null)
const rankExpanded = ref(false)
// 扫描范围：undefined=全市场（默认）/ 1000 / 300
const rankScope = ref<number | undefined>(undefined)

function setRankScope(value: number | undefined): void {
  rankScope.value = value
  void loadRank()
}

const STAGE_LABELS: Record<string, string> = {
  startup: '启动', main_up: '主升', pullback: '回抽', divergence: '背驰段', unclear: '不明确',
}

const positionInfo = computed(() => {
  const data = displayChart.value
  if (!data || !data.bars.length) return null
  const last = data.bars[data.bars.length - 1]
  const close = Number(last.close)
  const zones = [...data.zs].sort((a, b) => String(a.edt).localeCompare(String(b.edt)))
  const zone = zones[zones.length - 1]
  if (!zone) return { label: '无中枢', zone: null }
  if (close > zone.zg) return { label: '中枢上方', zone }
  if (close < zone.zd) return { label: '中枢下方', zone }
  return { label: '中枢内部', zone }
})
const positionLabel = computed(() => positionInfo.value?.label ?? '—')

const stageLabel = computed(() => {
  const events = displayInsight.value?.events.items ?? []
  const latest = events[events.length - 1]
  const obs = (latest?.evidence?.obs ?? {}) as Record<string, unknown>
  const stage = ((obs.trend_stage ?? {}) as Record<string, unknown>).stage as string | undefined
  return stage ? (STAGE_LABELS[stage] ?? stage) : '—'
})

const latestSignalLabel = computed(() => {
  const events = displayInsight.value?.events.items ?? []
  if (!events.length) return '—'
  // 失效/过期信号只作历史，不能占据“最近信号”；若全部失效则明确标注。
  const active = [...events].reverse().find(
    event => event.status !== 'invalidated' && event.status !== 'expired',
  )
  const chosen = active ?? events[events.length - 1]
  const suffix = chosen.status === 'invalidated' ? '（已失效）'
    : chosen.status === 'expired' ? '（已过期）' : ''
  return `${chosen.kind} · ${chosen.confirmed_on ?? chosen.observed_on ?? '—'}${suffix}`
})

const prob5 = computed(() => {
  const horizons = displayInsight.value?.probability?.horizons ?? {}
  return horizons['5'] ?? null
})
const prob5Label = computed(() => {
  const value = prob5.value?.up_probability
  return value == null ? '—' : `${(value * 100).toFixed(1)}%`
})
const edge5Label = computed(() => {
  const value = prob5.value?.edge
  return value == null ? '—' : `${value > 0 ? '+' : ''}${(value * 100).toFixed(1)}pp`
})

const ZS_POS_LABELS: Record<string, string> = { above: '上方', inside: '内部', below: '下方' }
function zsPosLabel(value: string): string {
  return ZS_POS_LABELS[value] || value || '—'
}

async function loadRank(): Promise<void> {
  rankLoading.value = true
  rankError.value = null
  try {
    rank.value = await getChanRank({ horizon: 5, window: 10, basis: 'bi', limit: 100, universe_limit: rankScope.value })
  } catch (exc) {
    rank.value = null
    rankError.value = errorMessage(exc)
  } finally {
    rankLoading.value = false
  }
}
const ACCOUNT_OPS_KEY = 'chan.accountOps'
const ACCOUNT_SOURCE_KEY = 'chan.accountSource'

const showAccountOps = ref((() => {
  try { return localStorage.getItem(ACCOUNT_OPS_KEY) === '1' } catch { return false }
})())
const accountSource = ref<'real' | 'backtest'>((() => {
  try { return localStorage.getItem(ACCOUNT_SOURCE_KEY) === 'backtest' ? 'backtest' : 'real' } catch { return 'real' }
})())
const accountCookie = ref('')
const accountOverlay = ref<ChanAccountOverlay | null>(null)
const accountLoading = ref(false)
const accountError = ref<string | null>(null)

const accountAccounts = computed(() => accountOverlay.value?.meta.accounts ?? [])
const accountMarkers = computed(() => {
  const items = accountOverlay.value?.items ?? []
  const prefix = accountSource.value === 'real' ? '实' : '回'
  return items
    .filter(item => item.price > 0)
    .map(item => ({
      date: item.date,
      side: item.side,
      price: item.price,
      quantity: item.quantity,
      label: `${prefix}${item.side === 'buy' ? '买' : '卖'} ${item.price.toFixed(2)}`,
    }))
})
const accountHolding = computed(() => {
  const holding = accountOverlay.value?.holding
  if (!holding || holding.quantity <= 0 || holding.average_price == null) return null
  return {
    average_price: holding.average_price,
    quantity: holding.quantity,
    label: `${accountSource.value === 'real' ? '实盘' : '回测'}成本 ${holding.average_price.toFixed(2)}`,
  }
})
const accountNote = computed(() => accountOverlay.value?.meta.notes?.[0] ?? '')
const showTrades = computed(() => showAccountOps.value && !replayEnabled.value)

async function loadAccountOps(): Promise<void> {
  if (!showAccountOps.value) {
    accountOverlay.value = null
    accountError.value = null
    return
  }
  accountLoading.value = true
  accountError.value = null
  try {
    accountOverlay.value = await getChanAccountOps({
      symbol: activeSecurity.value,
      source: accountSource.value,
      account: accountCookie.value || undefined,
      start: start.value,
      end: end.value,
    })
    const resolved = accountOverlay.value?.meta.account ?? ''
    if (resolved && resolved !== accountCookie.value) accountCookie.value = resolved
  } catch (exc) {
    accountOverlay.value = null
    accountError.value = errorMessage(exc)
  } finally {
    accountLoading.value = false
  }
}

function toggleAccountOps(value: boolean): void {
  showAccountOps.value = value
  try { localStorage.setItem(ACCOUNT_OPS_KEY, value ? '1' : '0') } catch { /* 忽略 */ }
  if (value) void loadAccountOps()
  else accountOverlay.value = null
}

function setAccountSource(value: 'real' | 'backtest'): void {
  accountSource.value = value
  accountCookie.value = ''
  try { localStorage.setItem(ACCOUNT_SOURCE_KEY, value) } catch { /* 忽略 */ }
  void loadAccountOps()
}

function onAccountChange(value: string): void {
  accountCookie.value = value
  void loadAccountOps()
}

const poolExpanding = ref(false)
const poolScopeLabel = computed(() => {
  if (rankScope.value === undefined) return '全市场'
  return `前 ${rankScope.value} 只`
})

async function expandPool(): Promise<void> {
  if (poolExpanding.value) return
  try {
    await ElMessageBox.confirm(
      '全市场扫描可能需要数分钟，期间池化样本保持当前值，完成后自动刷新。继续？',
      '扩大池化样本',
      { type: 'warning', confirmButtonText: '开始扫描', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  poolExpanding.value = true
  try {
    rankScope.value = undefined
    await loadRank()
    let attempt = 0
    while (rank.value?.meta?.cache === 'warming' && attempt < 20) {
      await new Promise(resolve => setTimeout(resolve, 15000))
      await loadRank()
      attempt += 1
    }
    if (rank.value?.meta?.cache === 'warming') {
      ElMessage.warning('全市场扫描仍在进行，完成后会自动使用更大池化样本；也可稍后点刷新')
      return
    }
    await loadInsight()
    const pooled = insight.value?.probability?.horizons?.['5']?.pooled?.sample_size
    ElMessage.success(pooled ? `池化样本已更新：${pooled}` : '池化样本已更新')
  } finally {
    poolExpanding.value = false
  }
}

const hotLoading = ref(false)
const hotError = ref<string | null>(null)

const watchlist = ref<ChanWatchItem[]>([])
const watchLoading = ref(false)
const watchError = ref<string | null>(null)

const positions = ref<DeskPosition[]>([])
const positionLoading = ref(false)
const positionError = ref<string | null>(null)

const drawer = ref(false)

const prefs = ref<ChanIndicatorPreferences>((() => {
  try {
    return parseChanPreferences(localStorage.getItem(CHAN_PREF_KEY))
  } catch {
    return parseChanPreferences(null)
  }
})())

const showFx = computed(() => prefs.value.fx)
const showMa = computed(() => prefs.value.maPeriods.length > 0)
const showMacd = computed(() => prefs.value.subs.includes('MACD'))
const showVol = computed(() => prefs.value.subs.includes('VOL'))
const showAtr = computed(() => prefs.value.subs.includes('ATR'))
const showBi = computed(() => prefs.value.bi)
const showXd = computed(() => prefs.value.xd)
const showZs = computed(() => prefs.value.zs)
const showSignals = computed(() => prefs.value.signals)

watch(prefs, value => {
  try { localStorage.setItem(CHAN_PREF_KEY, serializeChanPreferences(value)) } catch { /* 隐私模式忽略 */ }
}, { deep: true })

// 工具箱里的高级别叠加开关 → 触发对应请求
watch(() => [prefs.value.overlayW, prefs.value.overlayM], ([wantW, wantM]) => {
  const desired = new Set<ChanFreq>()
  if (wantW && (HIGHER_LEVEL[chartLevel.value] ?? []).includes('W')) desired.add('W')
  if (wantM && (HIGHER_LEVEL[chartLevel.value] ?? []).includes('M')) desired.add('M')
  overlayLevels.value = [...desired]
  void Promise.all([...desired].map(loadOverlay))
})

const FREQ_META = Object.fromEntries(CHAN_FREQS.map(f => [f.value, f])) as Record<
  ChanFreq, { value: ChanFreq; label: string; hint: string }
>
const meta = computed(() => chartData.value?.meta ?? null)
const rows = computed(() => table.value?.rows ?? [])
const activeSecurity = computed(() => normalizeSecurityId(symbol.value))
const isWatched = computed(() => watchlist.value.some(i => i.security_id === activeSecurity.value))

const availableOverlays = computed(() => HIGHER_LEVEL[chartLevel.value] ?? [])
const overlayLayers = computed(() =>
  overlayLevels.value
    .filter(freq => (HIGHER_LEVEL[chartLevel.value] ?? []).includes(freq))
    .map(freq => ({
      key: freq,
      label: `${OVERLAY_LABEL[freq] ?? freq}中枢`,
      color: ZONE_OVERLAY_COLORS[freq] ?? '#8b98a5',
      zs: overlayData.value[freq]?.zs ?? [],
    }))
    .filter(layer => layer.zs.length > 0),
)

const STATE_LABEL: Record<string, string> = {
  available: '可用',
  degraded: '降级',
  partial: '部分覆盖',
  unavailable: '不可用',
  unsupported: '不支持',
  pending: '待确认',
  confirmed: '已确认',
  invalidated: '已失效',
  expired: '已过期',
}

/** 指标表时间列：日/周/月只显示日期，分钟级保留时分。 */
function rowTime(value: string): string {
  if (!value) return '—'
  return chartLevel.value === '60m' ? value.slice(0, 16) : value.slice(0, 10)
}

function stateLabel(state: string | undefined): string {
  if (!state) return '—'
  return STATE_LABEL[state] ?? state
}

const resolvedName = ref('')

const securityName = computed(() => {
  const id = activeSecurity.value
  return hot.value?.items.find(i => i.security_id === id)?.name
    || watchlist.value.find(i => i.security_id === id)?.name
    || String(positions.value.find(p => normalizePositionId(p) === id)?.name || '')
    || resolvedName.value
})

const holding = computed(() => {
  const id = activeSecurity.value
  const row = positions.value.find(p => normalizePositionId(p) === id)
  if (!row) return null
  return {
    quantity: row.quantity == null ? undefined : Number(row.quantity),
    average_price: row.average_price == null ? undefined : Number(row.average_price),
    float_profit: row.float_profit == null ? undefined : Number(row.float_profit),
  }
})

const summary = computed(() => {
  const d = displayChart.value
  if (!d) return ''
  return `${d.meta.bars} 根 K 线 · 笔 ${d.bi.length} · 线段 ${d.xd.length} · 中枢 ${d.zs.length} · 买卖点 ${d.signals.length}`
})

function normalizePositionId(p: DeskPosition): string {
  const raw = String(p.security_id || p.instrument_id || p.code || '')
  if (raw.includes(':')) return raw.replace(':', '')
  const market = String(p.market || '')
  return market && raw ? `${market}${raw}` : raw
}

/** 请求窗口：直接用用户选择的起止日，能显示多少由已采集范围决定（不静默裁剪起点）。 */
function rangeFor(): { start: string; end: string } {
  return { start: start.value, end: end.value }
}

function resolveError(exc: unknown): string {
  return errorMessage(exc)
}

async function loadChart(): Promise<void> {
  const level = chartLevel.value
  const range = rangeFor()
  const data = await getChanChart({
    symbol: activeSecurity.value, start: range.start, end: range.end,
    basis: basis.value, freq: level,
  })
  chartData.value = data
}

async function loadOverlay(freq: ChanFreq): Promise<void> {
  const range = rangeFor()
  try {
    const data = await getChanChart({
      symbol: activeSecurity.value, start: range.start, end: range.end,
      basis: basis.value, freq,
    })
    overlayData.value = { ...overlayData.value, [freq]: data }
    overlayErrors.value = { ...overlayErrors.value, [freq]: '' }
  } catch (exc) {
    overlayData.value = { ...overlayData.value, [freq]: undefined }
    overlayErrors.value = { ...overlayErrors.value, [freq]: resolveError(exc) }
  }
}

async function loadTable(): Promise<void> {
  if (!tableOpen.value) return
  const range = rangeFor()
  tableLoading.value = true
  tableError.value = null
  try {
    table.value = await getChanTable({
      symbol: activeSecurity.value, start: range.start, end: range.end,
      basis: basis.value, freq: chartLevel.value, order: 'desc', limit: 200,
    })
  } catch (exc) {
    table.value = null
    tableError.value = errorMessage(exc)
  } finally {
    tableLoading.value = false
  }
}

const replay = ref<ChanReplay | null>(null)
const replayLoading = ref(false)
const replayError = ref<string | null>(null)
const replayEnabled = ref(false)
const replayCursor = ref(0)
const replayPlaying = ref(false)
let replayTimer: ReturnType<typeof setInterval> | null = null

const replayStep = computed(() => replay.value?.steps?.[replayCursor.value] ?? null)

const displayChart = computed<ChanChartData | null>(() => {
  const base = chartData.value
  const step = replayStep.value
  if (!replayEnabled.value || !base || !step) return base
  return {
    ...base,
    // 回放时 K 线也只画到游标（否则图上仍是全历史）
    bars: base.bars.filter((bar) => String(bar.dt).slice(0, 10) <= step.as_of),
    fx: clipByEnd(base.fx, step.as_of, 'dt'),
    bi: clipByEnd(base.bi, step.as_of, 'edt'),
    xd: clipByEnd(base.xd, step.as_of, 'edt'),
    zs: clipByEnd(base.zs, step.as_of, 'edt'),
    signals: clipSignals(base.signals, step.as_of),
  }
})

const displayInsight = computed<ChanInsight | null>(() => {
  const base = insight.value
  const step = replayStep.value
  if (!replayEnabled.value || !base || !step) return base
  const cutoff = step.as_of
  return {
    ...base,
    events: {
      items: base.events.items.filter(
        (event) => (event.confirmed_on || '') !== '' && (event.confirmed_on as string) <= cutoff,
      ),
      count: base.events.items.filter(
        (event) => (event.confirmed_on || '') !== '' && (event.confirmed_on as string) <= cutoff,
      ).length,
    },
    probability: step.probability,
  }
})

function stopReplayTimer(): void {
  if (replayTimer) {
    clearInterval(replayTimer)
    replayTimer = null
  }
  replayPlaying.value = false
}

async function loadReplay(): Promise<void> {
  if (chartLevel.value !== 'D') {
    replayError.value = '逐根回放只支持日线'
    replayEnabled.value = false
    return
  }
  replayLoading.value = true
  replayError.value = null
  try {
    replay.value = await getChanReplay({
      symbol: activeSecurity.value,
      start: start.value,
      end: end.value,
      basis: basis.value,
      history_start: start.value < '2020-01-01' ? start.value : '2020-01-01',
      window: 250,
    })
    replayCursor.value = 0
    stopReplayTimer()
  } catch (exc) {
    replay.value = null
    replayError.value = errorMessage(exc)
  } finally {
    replayLoading.value = false
  }
}

async function toggleReplay(): Promise<void> {
  if (replayEnabled.value) {
    replayEnabled.value = false
    stopReplayTimer()
    return
  }
  replayEnabled.value = true
  if (!replay.value) await loadReplay()
  if (replay.value?.steps.length) replayCursor.value = replay.value.steps.length - 1
}

function stepReplay(delta: number): void {
  const total = replay.value?.steps.length ?? 0
  if (!total) return
  stopReplayTimer()
  replayCursor.value = Math.min(Math.max(replayCursor.value + delta, 0), total - 1)
}

function togglePlay(): void {
  if (replayPlaying.value) {
    stopReplayTimer()
    return
  }
  const total = replay.value?.steps.length ?? 0
  if (!total) return
  if (replayCursor.value >= total - 1) replayCursor.value = 0
  replayPlaying.value = true
  replayTimer = setInterval(() => {
    const last = (replay.value?.steps.length ?? 1) - 1
    if (replayCursor.value >= last) {
      stopReplayTimer()
      return
    }
    replayCursor.value += 1
  }, 700)
}

onUnmounted(stopReplayTimer)

const insightLevelNote = computed(() =>
  chartLevel.value === 'D'
    ? ''
    : `日线口径（当前图表为 ${FREQ_META[chartLevel.value]?.label ?? chartLevel.value}）`,
)

async function loadScore(): Promise<void> {
  const seq = ++scoreSeq.value
  scoreLoading.value = true
  scoreError.value = null
  try {
    const payload = await getChanScore({
      symbol: activeSecurity.value,
      start: start.value,
      end: end.value,
      basis: basis.value,
      history_start: start.value < '2020-01-01' ? start.value : '2020-01-01',
    })
    if (seq === scoreSeq.value) score.value = payload
  } catch (exc) {
    if (seq === scoreSeq.value) {
      score.value = null
      scoreError.value = errorMessage(exc)
    }
  } finally {
    if (seq === scoreSeq.value) scoreLoading.value = false
  }
}

async function loadInsight(): Promise<void> {
  // 非日线级别也展示日线口径的事件/概率，仅在卡片上注明，不报错
  const seq = ++insightSeq.value
  insightLoading.value = true
  insightError.value = null
  try {
    const payload = await getChanInsight({
      symbol: activeSecurity.value,
      start: start.value,
      end: end.value,
      basis: basis.value,
      history_start: start.value < '2020-01-01' ? start.value : '2020-01-01',
    })
    if (seq === insightSeq.value) insight.value = payload
  } catch (exc) {
    if (seq === insightSeq.value) {
      insight.value = null
      insightError.value = errorMessage(exc)
    }
  } finally {
    if (seq === insightSeq.value) insightLoading.value = false
  }
}

async function load(): Promise<void> {
  const normalized = normalizeSecurityId(symbol.value)
  if (!/^(SH|SZ|BJ)\d{6}$/.test(normalized)) {
    error.value = '代码需形如 SH600000 / 600000'
    ElMessage.error(error.value)
    return
  }
  symbol.value = normalized
  error.value = null
  loading.value = true
  insight.value = null
  insightError.value = null
  score.value = null
  void loadInsight()
  void loadScore()
  overlayData.value = {}
  overlayErrors.value = {}
  try {
    const overlays = overlayLevels.value.filter(f => (HIGHER_LEVEL[chartLevel.value] ?? []).includes(f))
    await Promise.all([loadChart(), ...overlays.map(loadOverlay)])
    const notes = overlays
      .filter(f => overlayErrors.value[f])
      .map(f => `${OVERLAY_LABEL[f]}中枢不可用：${overlayErrors.value[f]}`)
    if (notes.length) ElMessage.warning(notes.join('；'))
    else ElMessage.success(`${normalized} ${FREQ_META[chartLevel.value]?.label} 已绘制`)
    if (tableOpen.value) await loadTable()
    if (showAccountOps.value) await loadAccountOps()
    try { localStorage.setItem(LAST_KEY, normalized) } catch { /* 隐私模式忽略 */ }
    // 通过热门/上次记忆/手输代码进入时也计入"最近访问"
    rememberRecent(normalized, securityName.value || '')
    resolvedName.value = ''
    void resolveSecurityName(activeSecurity.value).then(name => {
      if (name && activeSecurity.value === normalized) resolvedName.value = name
    })
  } catch (exc) {
    chartData.value = null
    error.value = errorMessage(exc)
    ElMessage.error(error.value)
  } finally {
    loading.value = false
  }
}

async function loadVpaHot(): Promise<void> {
  vpaHotLoading.value = true
  vpaHotError.value = null
  try {
    const payload = await getHotSecurities(30, 90)  // VPA 上限 30
    vpaHot.value = payload.items
  } catch (exc) {
    vpaHot.value = []
    vpaHotError.value = errorMessage(exc)
  } finally {
    vpaHotLoading.value = false
  }
}

async function loadHot(refresh = false, attempt = 0): Promise<void> {
  hotLoading.value = true
  hotError.value = null
  try {
    hot.value = await getChanHot({ limit: 40, window: 10, basis: basis.value })
    if (refresh) ElMessage.success(`信号榜：${hot.value.items.length} 只`)
    if (hot.value.meta.state === 'warming' && attempt < 2) {
      setTimeout(() => { void loadHot(false, attempt + 1) }, 4000)
    }
  } catch (exc) {
    hot.value = null
    hotError.value = errorMessage(exc)
  } finally {
    hotLoading.value = false
  }
}

async function loadWatchlist(): Promise<void> {
  watchLoading.value = true
  watchError.value = null
  try {
    watchlist.value = (await getChanWatchlist()).items
  } catch (exc) {
    watchlist.value = []
    watchError.value = errorMessage(exc)
  } finally {
    watchLoading.value = false
  }
}

async function loadPositions(): Promise<void> {
  positionLoading.value = true
  positionError.value = null
  try {
    const accounts = await listDeskAccounts('backtest')
    const chunks = await Promise.all(
      accounts.slice(0, 3).map(a => getDeskAccount(a.account_cookie, 'backtest').catch(() => null)),
    )
    const seen = new Set<string>()
    positions.value = chunks
      .flatMap(c => c?.positions ?? [])
      .filter(p => {
        const key = String(p.security_id || p.instrument_id || p.code || '')
        if (!key || seen.has(key)) return false
        seen.add(key)
        return true
      })
  } catch (exc) {
    positions.value = []
    positionError.value = errorMessage(exc)
  } finally {
    positionLoading.value = false
  }
}

async function toggleWatch(): Promise<void> {
  if (isWatched.value) {
    await removeChanWatch(activeSecurity.value)
    ElMessage.success('已移出自选')
  } else {
    const name = hot.value?.items.find(i => i.security_id === activeSecurity.value)?.name || ''
    await addChanWatch(activeSecurity.value, name)
    ElMessage.success('已加入自选')
  }
  await loadWatchlist()
}

async function removeWatch(securityId: string): Promise<void> {
  await removeChanWatch(securityId)
  await loadWatchlist()
}

function selectSecurity(securityId: string): void {
  symbol.value = normalizeSecurityId(securityId)
  drawer.value = false
  void load()
}

// 用 watch 而不是 @change：v-model 会先改 chartLevel，@change 里再比较相等会永远成立
watch(chartLevel, async (freq) => {
  overlayLevels.value = overlayLevels.value.filter(f => (HIGHER_LEVEL[freq] ?? []).includes(f))
  await load()
})

// 中枢口径变化必须重算图表，否则会出现“选择线段中枢、图上仍是笔中枢”的错配
watch(basis, async () => {
  overlayData.value = {}
  overlayErrors.value = {}
  await load()
})

async function toggleOverlay(freq: ChanFreq, enabled: boolean): Promise<void> {
  if (enabled) {
    overlayLevels.value = [...new Set([...overlayLevels.value, freq])]
    await loadOverlay(freq)
  } else {
    overlayLevels.value = overlayLevels.value.filter(f => f !== freq)
  }
}

async function toggleTable(): Promise<void> {
  tableOpen.value = !tableOpen.value
  if (tableOpen.value) await loadTable()
}

function localDay(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

/** 刷新窗口：最近 180 天（用户 2026-11-11 指定）。 */
const REFRESH_DAYS = 180

function isWeekend(d: Date): boolean {
  return d.getDay() === 0 || d.getDay() === 6
}

/** 从给定日期往前推一个交易日（先减一天，再跳过周末）。 */
function previousTradingDay(d: Date): Date {
  const out = new Date(d)
  out.setDate(out.getDate() - 1)
  while (isWeekend(out)) out.setDate(out.getDate() - 1)
  return out
}

/** 最近一个已收盘的交易日：今天 15:00 前/周末都回退。 */
function lastClosedTradingDay(): Date {
  const now = new Date()
  return now.getHours() >= 15 && !isWeekend(now) ? new Date(now) : previousTradingDay(now)
}

/**
 * 刷新截止日：**当天已出的行情也要拉到**。
 *
 * - 分钟线：交易日的 9:30 之后当天就有已完成的 bar，直接用今天；
 *   未完成的 bar 由后端 normalizer 过滤，不会写假数据。
 * - 日线/周线/月线：15:00 收盘后当天才算完成，收盘前回退到上一交易日。
 * - 周末回退到最近工作日。
 */
function refreshEndDate(period: CollectionPeriod): string {
  const now = new Date()
  if (period === '60min') {
    // 当天只要有已完成的 60 分钟 bar 就取今天；未完成的由后端过滤
    return localDay(isWeekend(now) ? previousTradingDay(now) : now)
  }
  return localDay(lastClosedTradingDay())
}

/** 级别 → 采集周期；月线由日线聚合，所以刷新日线。 */
function periodOf(freq: ChanFreq): CollectionPeriod {
  if (freq === '60m') return '60min'
  if (freq === 'W') return 'week'
  return 'day'
}

const refreshing = ref(false)

async function refreshQuotes(): Promise<void> {
  const security = activeSecurity.value
  const market = security.slice(0, 2)
  const code = security.slice(2)
  const period = periodOf(chartLevel.value)
  const derived = chartLevel.value === 'M' ? '（月线由日线聚合，刷新日线即可）' : ''
  const end = refreshEndDate(period)
  const startDate = new Date(`${end}T00:00:00`)
  startDate.setDate(startDate.getDate() - REFRESH_DAYS)
  const start = localDay(startDate)
  try {
    await ElMessageBox.confirm(
      `将向共享行情库（192.168.1.35）增量写入 ${security} 的 ${period} 行情${derived}，`
      + `范围 ${start} ~ ${end}（最近 ${REFRESH_DAYS} 天，含当日已完成的 bar）。是否继续？`,
      '刷新行情',
      { confirmButtonText: '开始刷新', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  refreshing.value = true
  try {
    const submit = (endDate: string) => createCollectionTask({
      start_date: start, end_date: endDate, mode: 'incremental', period,
      scope: 'specified', securities: [`${market}:${code}`], source_mode: 'tdx_protocol',
    })
    let task
    try {
      task = await submit(end)
    } catch (exc) {
      // 后端对"未收盘日线"会 400；退一个交易日再试一次，避免时钟口径差异直接失败
      const message = errorMessage(exc)
      if (message.includes('latest potentially closed day')) {
        const fallback = localDay(previousTradingDay(new Date(`${end}T00:00:00`)))
        task = await submit(fallback)
      } else {
        throw exc
      }
    }
    ElMessage.info(`已提交采集任务 ${task.task_id.slice(0, 8)}…`)
    const deadline = Date.now() + 60_000
    let snapshot = task
    let queuedTicks = 0
    while (Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 2000))
      snapshot = await getCollectionTask(task.task_id)
      if (['completed', 'partial', 'failed', 'cancelled', 'interrupted', 'unsupported'].includes(snapshot.status)) break
      // 已有采集任务占用队列时会一直 queued：明确告知，不假装在跑
      if (snapshot.status === 'queued' && ++queuedTicks >= 5) break
    }
    if (snapshot.status === 'completed') {
      ElMessage.success(`行情已更新（${snapshot.succeeded}/${snapshot.total}），正在重绘`)
      await load()
    } else if (snapshot.status === 'partial') {
      ElMessage.warning(`部分完成（成功 ${snapshot.succeeded} / 失败 ${snapshot.failed}），已重绘`)
      await load()
    } else if (snapshot.status === 'failed') {
      ElMessage.error(`采集失败：${snapshot.error || snapshot.reasons?.join('；') || '未知原因'}`)
    } else if (snapshot.status === 'queued') {
      ElMessage.warning('已排队：当前有其他采集任务在运行，完成后刷新页面即可看到新行情')
    } else {
      ElMessage.warning(`任务状态：${snapshot.status}（${snapshot.processed}/${snapshot.total}），稍后刷新页面可看到新数据`)
    }
  } catch (exc) {
    const message = errorMessage(exc)
    if (message.includes('409') || message.includes('active')) {
      ElMessage.warning('已有同周期采集任务在运行，请稍后再试或等待其完成')
    } else {
      ElMessage.error(`刷新行情失败：${message}`)
    }
  } finally {
    refreshing.value = false
  }
}

function openDrawer(): void {
  drawer.value = true
  void loadWatchlist()
  void loadPositions()
}

onMounted(() => {
  void load()
  void loadVpaHot()
  void loadHot()
  void loadWatchlist()
  void loadRank()
})
</script>

<template>
  <div class="chan-view">
    <div class="chan-body">
      <div class="chan-main">
      <PanelCard title="缠论结构分析" subtitle="CHAN STRUCTURE" :loading="loading" :error="error" @retry="load">
      <template #extra>
        <StatusTag :status="meta?.state ?? 'unknown'" />
      </template>

      <SecurityDetailBar
        :chart="chartData"
        :security="activeSecurity"
        :name="securityName"
        :level-label="FREQ_META[chartLevel]?.label"
        :watched="isWatched"
        :holding="holding"
        :refreshing="refreshing"
        @toggle-watch="toggleWatch"
        @refresh="refreshQuotes"
      />

      <div class="status-strip">
        <span class="status-item"><span class="eyebrow">中枢位置</span><strong>{{ positionLabel }}</strong></span>
        <span class="status-item"><span class="eyebrow">走势阶段</span><strong>{{ stageLabel }}</strong></span>
        <span class="status-item"><span class="eyebrow">最近信号</span><strong>{{ latestSignalLabel }}</strong></span>
        <span class="status-item"><span class="eyebrow">5 日上涨概率</span><strong class="up">{{ prob5Label }}</strong></span>
        <span class="status-item"><span class="eyebrow">相对基准</span><strong>{{ edge5Label }}</strong></span>
      </div>

      <div class="toolbar">
        <SecuritySearch
          v-model="symbol" width="190px" placeholder="代码或名称，如 600000"
          @select="load" @enter="load"
        />
        <el-date-picker v-model="start" type="date" value-format="YYYY-MM-DD" placeholder="开始" size="small" style="width: 126px" />
        <el-date-picker v-model="end" type="date" value-format="YYYY-MM-DD" placeholder="结束" size="small" style="width: 126px" />
        <el-radio-group v-model="chartLevel" size="small">
          <el-radio-button v-for="f in CHAN_FREQS" :key="f.value" :value="f.value" :label="f.value">
            {{ f.label }}
          </el-radio-button>
        </el-radio-group>
        <el-select v-model="basis" size="small" style="width: 104px">
          <el-option label="笔中枢" value="bi" />
          <el-option label="线段中枢" value="xd" />
        </el-select>
        <el-button type="primary" size="small" :loading="loading" @click="load">绘制</el-button>
      </div>

      <div class="toolbar toolbar-secondary">
        <ChanToolbox
          v-model="prefs"
          :bar-count="chartData?.bars.length ?? 0"
          :overlay-options="availableOverlays"
        />
        <span class="group-label">主图 {{ FREQ_META[chartLevel]?.label }} · 副图 {{ prefs.subs.join(' + ') || '无' }}</span>
      </div>

      <div class="toolbar toolbar-account">
        <el-switch
          :model-value="showAccountOps"
          active-text="账户操作"
          size="small"
          @update:model-value="toggleAccountOps(!!$event)"
        />
        <el-radio-group
          :model-value="accountSource"
          size="small"
          :disabled="!showAccountOps"
          @update:model-value="setAccountSource($event as 'real' | 'backtest')"
        >
          <el-radio-button value="real" label="real">实盘账户</el-radio-button>
          <el-radio-button value="backtest" label="backtest">回测账户</el-radio-button>
        </el-radio-group>
        <el-select
          v-if="showAccountOps && accountAccounts.length > 1"
          :model-value="accountCookie"
          size="small"
          style="width: 150px"
          @update:model-value="onAccountChange(String($event))"
        >
          <el-option v-for="cookie in accountAccounts" :key="cookie" :label="cookie" :value="cookie" />
        </el-select>
        <span v-if="accountLoading" class="muted">读取账户操作…</span>
        <span v-else-if="accountError" class="replay-error">{{ accountError }}</span>
        <span v-else-if="showAccountOps && accountNote" class="muted">{{ accountNote }}</span>
        <span v-else-if="showAccountOps && !accountMarkers.length && !accountHolding" class="muted">
          该账户在此标的无持仓或操作
        </span>
        <span v-else-if="showAccountOps" class="muted">
          {{ accountMarkers.length }} 个操作点<template v-if="accountHolding"> · 持仓成本线</template>
        </span>
      </div>

      <p class="summary-line">
        <span>{{ summary }}</span>
        <span v-if="meta" class="muted">参数 {{ meta.params_hash }} · {{ meta.symbol }}</span>
        <span v-if="chartLevel === '60m'" class="muted">60 分钟数据取 stock_min，仅展示已走完的 bar</span>
      </p>

      <div class="replay-bar">
        <span class="eyebrow">历史逐根回放</span>
        <el-button size="small" :loading="replayLoading" @click="toggleReplay">
          {{ replayEnabled ? '退出回放' : '进入回放' }}
        </el-button>
        <template v-if="replayEnabled">
          <el-button size="small" @click="togglePlay">{{ replayPlaying ? '暂停' : '播放' }}</el-button>
          <el-button size="small" :disabled="replayCursor <= 0" @click="stepReplay(-1)">上一根</el-button>
          <el-button size="small" :disabled="replayCursor >= (replay?.steps.length ?? 0) - 1" @click="stepReplay(1)">下一根</el-button>
          <el-slider v-model="replayCursor" :min="0" :max="Math.max((replay?.steps.length ?? 1) - 1, 0)"
                     :show-tooltip="false" class="replay-slider" />
          <span class="mono muted">{{ replayStep?.as_of || '—' }} · {{ replayCursor + 1 }}/{{ replay?.steps.length ?? 0 }}</span>
        </template>
        <span v-if="replayError" class="replay-error">{{ replayError }}</span>
        <span v-else-if="replayEnabled" class="muted replay-note">
          笔 {{ replayStep?.structure?.bi ?? '—' }} · 线段 {{ replayStep?.structure?.xd ?? '—' }} ·
          中枢 {{ replayStep?.structure?.zs ?? '—' }} · K 线 {{ displayChart?.bars.length ?? '—' }} ·
          事件与概率按游标时点重算（PIT），非收益预测
        </span>
      </div>

      <ChanChart
        v-if="displayChart"
        :bars="displayChart.bars"
        :fx="displayChart.fx"
        :bi="displayChart.bi"
        :xd="displayChart.xd"
        :zs="displayChart.zs"
        :signals="displayChart.signals"
        :overlays="overlayLayers"
        :show-fx="showFx"
        :show-bi="showBi"
        :show-xd="showXd"
        :show-zs="showZs"
        :show-signals="showSignals"
        :show-ma="showMa"
        :ma-periods="prefs.maPeriods"
        :show-macd="showMacd"
        :show-vol="showVol"
        :show-atr="showAtr"
        :level-label="FREQ_META[chartLevel]?.label"
        :freq="chartLevel"
        :time-mode="chartLevel === '60m' ? 'datetime' : 'date'"
        :height="420"
        :trades="accountMarkers"
        :holding="accountHolding"
        :show-trades="showTrades"
      />

      <div v-if="chartData?.signals?.length" class="signal-row">
        <span class="signal-title">最近信号</span>
        <el-tag
          v-for="s in chartData.signals.slice(-6)"
          :key="s.uid"
          :type="s.direction > 0 ? 'danger' : 'success'"
          size="small"
        >
          {{ s.type }} · {{ s.dt.slice(0, 10) }} · {{ formatPrice(s.price_trigger) }}
        </el-tag>
      </div>
      </PanelCard>

      <ChanInsightPanels
        :sections="['probability']"
        :insight="displayInsight"
        :loading="insightLoading || replayLoading"
        :error="insightError || replayError"
        :security-name="securityName"
        :level-note="insightLevelNote"
        :replay-mode="replayEnabled"
        :expanding="poolExpanding"
        :pool-scope="poolScopeLabel"
        @retry="loadInsight"
        @expand="expandPool"
      />

      <ChanInsightPanels
        :sections="['events', 'backtest']"
        :insight="displayInsight"
        :loading="insightLoading || replayLoading"
        :error="insightError || replayError"
        :security-name="securityName"
        :level-note="insightLevelNote"
        :replay-mode="replayEnabled"
        :expanding="poolExpanding"
        :pool-scope="poolScopeLabel"
        @retry="loadInsight"
        @expand="expandPool"
      />
      </div>

      <div class="chan-side">
      <ChanScoreCard
        v-if="!replayEnabled"
        :score="score"
        :loading="scoreLoading"
        :error="scoreError"
        :security="activeSecurity"
        :backfilling="backfilling"
        @retry="loadScore"
        @backfill="backfillData"
      />

      <ChanInsightPanels
        :sections="['alerts']"
        :insight="displayInsight"
        :loading="insightLoading || replayLoading"
        :error="insightError || replayError"
        :security-name="securityName"
        :level-note="insightLevelNote"
        :replay-mode="replayEnabled"
        :expanding="poolExpanding"
        :pool-scope="poolScopeLabel"
        @retry="loadInsight"
        @expand="expandPool"
      />

      <SignalRankCard
        :rank="rank"
        :loading="rankLoading"
        :error="rankError"
        :expanded="rankExpanded"
        @retry="loadRank"
        @more="rankExpanded = !rankExpanded"
        @select="selectSecurity"
        :scope="rankScope"
        @scope="setRankScope"
      />

      <VpaHotCard
        :items="vpaHot"
        :loading="vpaHotLoading"
        :error="vpaHotError"
        :active-security="activeSecurity"
        :window-days="90"
        @select="selectSecurity"
        @more="openDrawer"
        @refresh="loadVpaHot"
      />
      </div>
    </div>

    <PanelCard v-if="tableOpen" title="指标数据表" :subtitle="`BAR STATE · ${FREQ_META[chartLevel]?.label}`"
               :loading="tableLoading" :error="tableError"
               :empty="!tableLoading && !tableError && rows.length === 0"
               empty-text="该级别没有可展示的 bar">
      <template #extra>
        <el-button link size="small" @click="toggleTable">收起</el-button>
      </template>
      <el-table :data="rows" size="small" height="300" border>
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ rowTime(row.dt) }}</template>
        </el-table-column>
        <el-table-column label="收盘" width="90">
          <template #default="{ row }">{{ formatPrice(row.close) }}</template>
        </el-table-column>
        <el-table-column prop="bi_dir" label="笔方向" width="80" />
        <el-table-column prop="bi_power" label="笔力度" width="90" />
        <el-table-column prop="zs_uid" label="中枢" width="110" />
        <el-table-column label="中枢位置" width="100">
          <template #default="{ row }">{{ zsPosLabel(row.zs_pos) }}</template>
        </el-table-column>
        <el-table-column label="信号" min-width="110">
          <template #default="{ row }">{{ row.signals?.join(',') || '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">{{ stateLabel(row.state) }}</template>
        </el-table-column>
      </el-table>
    </PanelCard>

    <SecurityDrawer
      v-model="drawer"
      :vpa-hot="vpaHot"
      :vpa-hot-loading="vpaHotLoading"
      :vpa-hot-error="vpaHotError"
      :hot="hot"
      :hot-loading="hotLoading"
      :hot-error="hotError"
      :watchlist="watchlist"
      :watch-loading="watchLoading"
      :watch-error="watchError"
      :positions="positions"
      :position-loading="positionLoading"
      :position-error="positionError"
      :active-security="activeSecurity"
      @select="selectSecurity"
      @remove="removeWatch"
      @refresh="loadHot(true)"
    />
  </div>
</template>

<style scoped>
.chan-view { display: flex; flex-direction: column; gap: 12px; }
.chan-body { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 12px; align-items: start; }
.chan-side { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.status-strip { display: flex; flex-wrap: wrap; gap: 18px; padding: 8px 10px; margin-bottom: 10px;
  border: 1px solid var(--border, rgba(148,163,184,.2)); border-radius: 8px;
  background: rgba(148,163,184,.06); }
.status-item { display: flex; flex-direction: column; gap: 2px; }
.status-item .eyebrow { font-size: 11px; color: var(--text-muted); }
.status-item strong { font-size: 14px; }
.status-item .up { color: var(--danger, #ff7875); }
.chan-main { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
@media (max-width: 1280px) { .chan-body { grid-template-columns: minmax(0, 1fr); } }
.head-actions { display: inline-flex; align-items: center; gap: 8px; }
.toolbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 6px; }
.toolbar-secondary { gap: 10px; margin-bottom: 4px; }
.toolbar-account {
  gap: 10px; margin-bottom: 8px; padding: 6px 10px;
  border: 1px solid var(--border-color); border-radius: var(--radius-sm);
  background: var(--bg-panel);
}
.group-label { color: var(--text-muted); font-size: 12px; }
.summary-line {
  display: flex; gap: 12px; align-items: baseline; flex-wrap: wrap;
  margin: 0 0 8px; font-size: 12px; color: var(--text-secondary, #c7d1dc);
}
.muted { color: var(--text-muted); }
.replay-bar {
  display: flex; gap: 8px; align-items: center; flex-wrap: wrap;
  margin: 0 0 10px; padding: 8px 10px;
  background: var(--surface-2, rgba(148, 163, 184, 0.08));
  border: 1px solid var(--border, rgba(148, 163, 184, 0.2));
  border-radius: 8px;
}
.replay-bar .eyebrow { color: var(--text-muted); font-size: 12px; }
.replay-slider { flex: 1 1 220px; min-width: 160px; margin: 0 8px; }
.replay-error { color: var(--danger, #ff7875); font-size: 12px; }
.replay-note { font-size: 12px; }
.chan-side { max-width: 420px; }

.signal-row { display: flex; gap: 8px; align-items: center; margin-top: 10px; flex-wrap: wrap; }
.signal-title { color: var(--text-muted); font-size: 12px; }
</style>
