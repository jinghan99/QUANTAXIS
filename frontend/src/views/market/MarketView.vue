<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatCard from '../../shared/components/StatCard.vue'
import KlineChart from '../../shared/components/KlineChart.vue'
import SecurityPicker from '../../components/market/SecurityPicker.vue'
import LiveQuoteStrip from '../../components/market/LiveQuoteStrip.vue'
import { getKline, searchSecurities, type KlineFreq, type Security } from '../../api/market'
import { getPositionOperations, type AccountModel, type PositionOperation } from '../../api/accounts'
import SecurityTag from '../../shared/components/SecurityTag.vue'
import StockEventPanels from '../../components/market/StockEventPanels.vue'
import SecurityBoardsPanel from '../../components/market/SecurityBoardsPanel.vue'
import type { ChartMarker, ChanLayers } from '../../shared/components/chartTypes'
import { useAsync } from '../../shared/composables/useAsync'
import { changeClass, formatCompact, formatDate, formatDateTime, formatNumber, formatPercent, formatPrice } from '../../shared/utils/format'
import { DEFAULT_RANGE_PRESET, rangeFor, rangePresets, shiftDays, todayIso, type RangePreset } from '../../shared/utils/dates'
import { fallbackWarning, loadKlineWithFallback, type KlineDisplayResponse } from '../../shared/utils/klineFallback'
import { getChanChart, type ChanChart } from '../../api/strategies/chan'

const route = useRoute()
const router = useRouter()
const requestedSecurity = String(route.query.security ?? '')
const security = ref(/^(SH|SZ|BJ):[0-9]{6}$/.test(requestedSecurity) ? requestedSecurity : 'SZ:000001')
const securityName = ref('')
const adjust = ref<'raw' | 'qfq'>('qfq')
const preset = ref<RangePreset>(DEFAULT_RANGE_PRESET)
const initial = rangeFor(preset.value)
const start = ref(initial.start)
const end = ref(initial.end)
const pickerOpen = ref(false)
const operations = ref<PositionOperation[]>([])
const showPositions = ref(true)
const operationModel = ref<'all' | AccountModel>('all')

const freq = ref<KlineFreq>('day')
const isMinute = computed(() => freq.value !== 'day')
const timeMode = computed<'date' | 'datetime'>(() => (isMinute.value ? 'datetime' : 'date'))
const freqLabel = computed(() => ({
  day: '日线', '60min': '60 分钟', '30min': '30 分钟', '15min': '15 分钟',
  '5min': '5 分钟', '1min': '1 分钟',
} as Record<KlineFreq, string>)[freq.value])

const kline = useAsync<KlineDisplayResponse>(signal =>
  isMinute.value
    // 分钟线不做前复权，也不做 QFQ→RAW 回退（stock_min 只有原始价）。
    ? getKline(security.value, start.value, end.value, 'raw', signal, freq.value)
    : loadKlineWithFallback(security.value, start.value, end.value, adjust.value, signal))

const effectiveAdjust = computed<'raw' | 'qfq'>(() =>
  kline.data.value?.adjustment ?? adjust.value)

const chan = useAsync<ChanChart | null>(signal => {
  // 缠论结构只在日线口径计算；分钟口径下不请求，避免口径混用。
  if (!security.value || isMinute.value) return Promise.resolve(null)
  const end = endDate()
  const historyStart = start.value && start.value < shiftDays(end, -730)
    ? start.value
    : shiftDays(end, -730)
  return getChanChart({
    symbol: security.value.replace(':', ''),
    start: historyStart,
    end,
    basis: 'bi',
    freq: 'D',
    adjust: effectiveAdjust.value,
  }, signal)
})

const chanLayers = computed<ChanLayers | null>(() => {
  const data = chan.data.value
  if (!data) return null
  const structureAdjust = data.meta.adjustment || data.meta.source?.adjustment || 'raw'
  const displayedAdjust = kline.data.value?.adjustment ?? adjust.value
  // 结构口径与主图不一致时宁可不画，也不把原始价结构贴到前复权 K 线上。
  if (structureAdjust !== displayedAdjust) return null
  const structureSnapshot = data.meta.source?.snapshot_id
  const shownSnapshot = kline.data.value?.snapshot_id
  if (structureAdjust === 'qfq' && structureSnapshot && shownSnapshot
      && structureSnapshot !== shownSnapshot) return null
  return {
    adjustment: structureAdjust,
    fx: data.fx.map(item => ({ dt: item.dt, mark: item.mark, grade: item.grade })),
    bi: data.bi.map(item => ({
      sdt: item.sdt, edt: item.edt, start: item.start, end: item.end, direction: item.direction,
    })),
    xd: data.xd.map(item => ({
      sdt: item.sdt, edt: item.edt, start: item.start, end: item.end, direction: item.direction,
    })),
    zs: data.zs.map(item => ({
      sdt: item.sdt, edt: item.edt, zg: item.zg, zd: item.zd, zz: item.zz, level: item.level,
    })),
    signals: data.signals.map(item => ({ dt: item.dt, direction: item.direction, text: item.type })),
  }
})

const chanNote = computed(() => {
  if (chan.loading.value) return '缠论结构加载中…'
  if (chan.error.value) return `缠论结构不可用：${chan.error.value}`
  const data = chan.data.value
  if (!data) return '结构数据未加载'
  const source = data.meta.source
  const window = source?.first_date && source?.last_date
    ? `${source.first_date} → ${source.last_date}`
    : '已加载窗口'
  const coverage = source?.coverage === 'partial'
    ? `；快照覆盖至 ${source.last_date ?? '—'}（请求至 ${endDate()}）`
    : ''
  const structureAdjust = data.meta.adjustment || source?.adjustment || 'raw'
  const displayedAdjust = kline.data.value?.adjustment ?? adjust.value
  const structureSnapshot = source?.snapshot_id
  const shownSnapshot = kline.data.value?.snapshot_id
  const adjustmentMismatch = structureAdjust !== displayedAdjust
  const snapshotMismatch = structureAdjust === 'qfq' && structureSnapshot && shownSnapshot
    && structureSnapshot !== shownSnapshot
  const mismatch = adjustmentMismatch
    ? '；与当前 K 线复权口径不一致，暂不叠加'
    : snapshotMismatch
      ? '；与当前 K 线的前复权快照不一致，暂不叠加'
      : ''
  return `结构按${structureAdjust === 'qfq' ? '前复权' : '不复权'}日线计算（${window}）${coverage}${mismatch}；只显示当前 K 线窗口内的结构。`
})

function endDate(): string {
  return end.value || todayIso()
}

const refreshedAt = ref('')
let refreshTimer: ReturnType<typeof setInterval> | null = null

async function reload(): Promise<void> {
  await kline.run()
  await chan.run()
  refreshedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
}

// 分钟口径下盘中每 50 秒刷新一次；页面不可见时暂停，避免后台空转。
function startAutoRefresh(): void {
  if (refreshTimer) return
  refreshTimer = setInterval(() => {
    if (!isMinute.value || document.visibilityState !== 'visible') return
    void kline.run()
    refreshedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  }, 50_000)
}

onUnmounted(() => {
  if (refreshTimer) clearInterval(refreshTimer)
  refreshTimer = null
})

const bars = computed(() => kline.data.value?.bars ?? [])
const latest = computed(() => bars.value.at(-1) ?? null)
const previous = computed(() => bars.value.at(-2) ?? null)
const change = computed(() => {
  if (!latest.value || !previous.value || !previous.value.close) return null
  return latest.value.close / previous.value.close - 1
})
const periodHigh = computed(() => bars.value.length ? Math.max(...bars.value.map(bar => bar.high)) : null)
const periodLow = computed(() => bars.value.length ? Math.min(...bars.value.map(bar => bar.low)) : null)
const totalAmount = computed(() => bars.value.reduce((sum, bar) => sum + bar.amount, 0))
const recentBars = computed(() => [...bars.value].reverse().slice(0, 30))
const coverageLabel = computed(() => {
  const data = kline.data.value
  if (!data) return '—'
  if (data.coverage === 'raw') return isMinute.value ? '分钟线 · 原始价' : '不复权'
  if (data.coverage === 'full') return '完整覆盖'
  return `快照覆盖 ${data.snapshot_coverage?.start ?? '?'} → ${data.snapshot_coverage?.end ?? '?'}`
})
const fallbackMessage = computed(() => fallbackWarning(kline.data.value))
const effectiveAdjustLabel = computed(() => {
  if (isMinute.value) return `${freqLabel.value} · 原始价`
  const data = kline.data.value
  if (data?.display_fallback) return '不复权（前复权快照不足）'
  return data?.adjustment === 'raw' || adjust.value === 'raw' ? '不复权' : '前复权'
})
const showCoverageWarning = computed(() =>
  !fallbackMessage.value && kline.data.value?.coverage === 'partial')

function applyPreset(value: RangePreset): void {
  preset.value = value
  const range = rangeFor(value)
  start.value = range.start
  end.value = range.end
  void reload()
}

const filteredOperations = computed<PositionOperation[]>(() => {
  if (operationModel.value === 'all') return operations.value
  return operations.value.filter(operation => operation.model === operationModel.value)
})
const backtestOperations = computed(() => operations.value.filter(operation => operation.model === 'backtest').length)
const realtimeOperations = computed(() => operations.value.filter(operation => operation.model === 'realtime').length)

async function loadOperations(): Promise<void> {
  try {
    operations.value = await getPositionOperations(security.value)
  } catch {
    operations.value = []
  }
}

function selectSecurity(item: Security): void {
  security.value = item.security_id
  securityName.value = item.name || ''
  void reload()
  void loadOperations()
}

async function resolveName(): Promise<void> {
  try {
    const payload = await searchSecurities(security.value.split(':')[1] ?? security.value, 10)
    const match = payload.securities.find(item => item.security_id === security.value)
    securityName.value = match?.name || ''
  } catch {
    securityName.value = ''
  }
}

function submit(): void {
  void reload()
  void loadOperations()
}

function openFunnelRun(runId: string): void {
  if (!runId) return
  void router.push({ path: `/strategies/funnel/stocks/${security.value}`, query: { run: runId } })
}

const positionMarkers = computed<ChartMarker[]>(() => {
  if (!showPositions.value || !filteredOperations.value.length || !bars.value.length) return []
  const dates = bars.value.map(bar => bar.date)
  const grouped = new Map<string, { time: string, tone: 'up' | 'down', label: string, count: number }>()
  for (const operation of filteredOperations.value) {
    const day = operation.trading_day || String(operation.created_at ?? '').slice(0, 10)
    if (!day) continue
    let index = dates.indexOf(day)
    if (index === -1) index = dates.findIndex(item => item >= day)
    if (index === -1) continue
    const buy = operation.kind === 'position_open'
    const tone = buy ? 'up' : 'down'
    const label = `${operationModelLabel(operation.model)}${buy ? '买' : '平'}`
    const key = `${dates[index]}|${label}`
    const existing = grouped.get(key)
    if (existing) existing.count += 1
    else grouped.set(key, { time: dates[index], tone, label, count: 1 })
  }
  return [...grouped.values()].map(item => ({
    time: item.time,
    tone: item.tone,
    text: item.count > 1 ? `${item.label}×${item.count}` : item.label,
  })).slice(-60)
})

function operationModelLabel(model: unknown): string {
  if (model === 'backtest') return '回测'
  if (model === 'realtime') return '实时'
  return '未知'
}

function operationLabel(kind: string): string {
  return kind === 'position_open' ? '买入' : kind === 'position_close' ? '平仓' : kind
}

function dayChange(index: number): number | null {
  const current = recentBars.value[index]
  const previous = recentBars.value[index + 1]
  if (!current || !previous || !previous.close) return null
  return current.close / previous.close - 1
}

onMounted(() => {
  const requested = String(route.query.security ?? '')
  if (/^(SH|SZ|BJ):[0-9]{6}$/.test(requested)) {
    security.value = requested
    securityName.value = ''
  }
  if (route.query.adjust === 'raw' || route.query.adjust === 'qfq') {
    adjust.value = route.query.adjust
  }
  if (route.query.model === 'backtest' || route.query.model === 'realtime') {
    operationModel.value = route.query.model
  }
  void reload()
  startAutoRefresh()
  void resolveName()
  void loadOperations()
})
</script>

<template>
  <div class="page">
    <div class="row market-back">
      <el-button size="small" text @click="router.push('/market')">← 返回行情中心</el-button>
      <span class="muted">行情 K 线</span>
    </div>
    <section class="panel toolbar">
      <div class="toolbar-main">
        <div class="field security-field">
          <span class="eyebrow">证券</span>
          <button type="button" class="security-button" @click="pickerOpen = true">
            <span class="mono">{{ security }}</span>
            <span class="muted">{{ securityName || '选择证券' }}</span>
          </button>
        </div>
        <div class="field">
          <span class="eyebrow">起止日期</span>
          <div class="row">
            <el-date-picker v-model="start" type="date" value-format="YYYY-MM-DD"
                            placeholder="开始" size="small" style="width: 140px" />
            <span class="muted">→</span>
            <el-date-picker v-model="end" type="date" value-format="YYYY-MM-DD"
                            placeholder="结束" size="small" style="width: 140px" />
          </div>
        </div>
        <div class="field">
          <span class="eyebrow">周期</span>
          <el-radio-group v-model="freq" size="small" @change="reload">
            <el-radio-button value="day">日线</el-radio-button>
            <el-radio-button value="60min">60 分</el-radio-button>
            <el-radio-button value="30min">30 分</el-radio-button>
            <el-radio-button value="15min">15 分</el-radio-button>
          </el-radio-group>
        </div>
        <div class="field" v-if="!isMinute">
          <span class="eyebrow">复权</span>
          <el-radio-group v-model="adjust" size="small">
            <el-radio-button value="qfq">前复权</el-radio-button>
            <el-radio-button value="raw">不复权</el-radio-button>
          </el-radio-group>
        </div>
        <el-button type="primary" :loading="kline.loading.value" @click="submit">查询</el-button>
      </div>
      <div class="preset-row">
        <el-button v-for="item in rangePresets" :key="item.id" size="small"
                   :type="preset === item.id ? 'primary' : 'default'"
                   :plain="preset !== item.id" @click="applyPreset(item.id)">
          {{ item.label }}
        </el-button>
        <span class="muted preset-hint">前复权快照按采集任务窗口保存，超出覆盖范围时会明确提示。</span>
      </div>
    </section>

    <el-alert v-if="fallbackMessage" type="warning" :closable="false" show-icon
              title="前复权快照不足，当前 K 线已明确切换为不复权"
              :description="fallbackMessage" />
    <el-alert v-else-if="showCoverageWarning" type="warning" :closable="false" show-icon
              title="当前前复权快照未覆盖完整请求窗口"
              :description="`数据来自快照 ${kline.data.value?.snapshot_id?.slice(0, 8) ?? '—'}，覆盖至 ${kline.data.value?.snapshot_coverage?.end ?? '—'}；更新更近的行情请先运行采集任务。`" />

    <LiveQuoteStrip :securities="[security]" />

    <div class="grid grid-4">
      <StatCard label="最新收盘" :value="formatPrice(latest?.close)" :loading="kline.loading.value"
                :hint="latest?.date || '—'" tone="primary" />
      <StatCard :label="isMinute ? '较前一根' : '日涨跌幅'" :value="formatPercent(change)"
                :loading="kline.loading.value"
                :tone="changeClass(change) === 'up' ? 'up' : changeClass(change) === 'down' ? 'down' : 'default'"
                :hint="isMinute ? '对比前一根 ' + freqLabel : '对比前一交易日收盘'" />
      <StatCard label="区间最高 / 最低" :value="`${formatPrice(periodHigh)} / ${formatPrice(periodLow)}`"
                :loading="kline.loading.value" hint="按最高价 / 最低价统计" />
      <StatCard label="区间成交额" :value="formatCompact(totalAmount)" :loading="kline.loading.value"
                :hint="`${bars.length} 根 K 线 · ${coverageLabel}`" tone="info" />
    </div>

    <PanelCard :title="`K 线 · ${security}`" :subtitle="effectiveAdjustLabel"
               :loading="kline.loading.value" :error="bars.length ? null : kline.error.value"
               :empty="!bars.length" :empty-text="kline.error.value ? '' : '该窗口没有数据'"
               @retry="reload">
      <template #extra>
        <span class="muted mono" v-if="kline.data.value">
          {{ kline.data.value.first_date }} → {{ kline.data.value.last_date }}
          <span v-if="kline.data.value.truncated"> · 已截断至 {{ kline.data.value.limit }} 根</span>
          <span v-if="isMinute"> · 数据截至 {{ latest?.date || '—' }} · 刷新于 {{ refreshedAt || '—' }}（延迟 ≤ 5 分钟）</span>
        </span>
      </template>
      <el-alert v-if="kline.error.value && bars.length" type="warning" :closable="false" show-icon
                :title="`刷新失败，仍显示上次成功加载的数据：${kline.error.value}`" class="refresh-alert" />
      <div class="marker-bar">
        <span class="eyebrow">持仓标记</span>
        <el-switch v-model="showPositions" size="small" />
        <el-radio-group v-model="operationModel" size="small">
          <el-radio-button value="all">全部</el-radio-button>
          <el-radio-button value="backtest">回测账户</el-radio-button>
          <el-radio-button value="realtime">实时账户</el-radio-button>
        </el-radio-group>
        <span class="muted marker-legend">
          <span class="up">▲ 买入</span>
          <span class="down">▼ 平仓</span>
          <span>回测 {{ backtestOperations }} 条 · 实时 {{ realtimeOperations }} 条</span>
          <span v-if="operationModel !== 'all'">当前筛选 {{ filteredOperations.length }} 条</span>
        </span>
      </div>
      <KlineChart :bars="bars" :height="480" advanced :markers="positionMarkers"
                  indicator-key="market"
                  :time-mode="timeMode"
                  :chan="isMinute ? null : chanLayers"
                  :chan-available="!isMinute"
                  :chan-note="chanNote"
                  :viewport-key="`${security}|${freq}|${adjust}|${kline.data.value?.adjustment ?? ''}|${start}|${end}`" />
    </PanelCard>

    <SecurityBoardsPanel :security="security" />

    <StockEventPanels :security="security" :start="start" :end="end"
                      :chan="chan.data.value"
                      :chan-loading="chan.loading.value"
                      :chan-error="chan.error.value"
                      @open-funnel-run="openFunnelRun" />

    <PanelCard v-if="filteredOperations.length" title="持仓操作"
               :subtitle="`手工买入 / 平仓记录 · ${operationModel === 'all' ? '全部账户' : operationModel === 'backtest' ? '回测账户' : '实时账户'} · ${filteredOperations.length} 条`" flush>
      <div class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr><th>日期</th><th>账户类型</th><th>类型</th><th>数量</th><th>价格</th><th>金额</th><th>账户</th><th>备注</th></tr>
          </thead>
          <tbody>
            <tr v-for="(operation, index) in filteredOperations" :key="`${operation.created_at}-${index}`">
              <td class="mono">{{ operation.trading_day || formatDate(operation.created_at) }}</td>
              <td>
                <el-tag size="small" :type="operation.model === 'realtime' ? 'success' : 'info'" effect="plain">
                  {{ operationModelLabel(operation.model) }}
                </el-tag>
              </td>
              <td :class="operation.kind === 'position_open' ? 'up' : 'down'">{{ operationLabel(operation.kind) }}</td>
              <td class="mono">{{ formatNumber(operation.quantity, 0) }}</td>
              <td class="mono">{{ formatPrice(operation.price) }}</td>
              <td class="mono">{{ formatNumber(operation.amount, 2) }}</td>
              <td class="muted">{{ operation.account_cookie || '—' }}</td>
              <td class="muted">{{ operation.note || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>

    <PanelCard title="逐日明细" subtitle="最近 30 个交易日" :loading="kline.loading.value"
               :empty="!recentBars.length" empty-text="暂无明细" flush>
      <div class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr>
              <th>日期</th><th>开盘</th><th>最高</th><th>最低</th><th>收盘</th>
              <th>涨跌幅</th><th>成交量</th><th>成交额</th><th v-if="kline.data.value?.adjustment === 'qfq'">复权因子</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(bar, index) in recentBars" :key="bar.date">
              <td>{{ bar.date }}</td>
              <td>{{ formatPrice(bar.open) }}</td>
              <td class="up">{{ formatPrice(bar.high) }}</td>
              <td class="down">{{ formatPrice(bar.low) }}</td>
              <td>{{ formatPrice(bar.close) }}</td>
              <td :class="changeClass(dayChange(index))">{{ formatPercent(dayChange(index)) }}</td>
              <td>{{ formatCompact(bar.vol) }}</td>
              <td>{{ formatCompact(bar.amount) }}</td>
              <td v-if="kline.data.value?.adjustment === 'qfq'">{{ formatNumber(bar.adj, 4) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>

    <SecurityPicker v-model="pickerOpen" @select="selectSecurity" />
  </div>
</template>

<style scoped>
.marker-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.marker-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 11px;
}

.refresh-alert {
  margin-bottom: 10px;
}

.toolbar {
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.toolbar-main {
  display: flex;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.security-field {
  min-width: 200px;
}

.security-button {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
  padding: 7px 12px;
  background: var(--bg-surface);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  color: var(--text-primary);
  cursor: pointer;
  transition: border-color var(--transition);
}

.security-button:hover {
  border-color: var(--color-primary);
}

.security-button .mono {
  font-size: 14px;
}

.security-button .muted {
  font-size: 11px;
}

.preset-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding-top: 10px;
  border-top: 1px solid var(--border-color);
}

.preset-hint {
  font-size: 11px;
  margin-left: auto;
}

@media (max-width: 860px) {
  .preset-hint {
    margin-left: 0;
    width: 100%;
  }
}
</style>
