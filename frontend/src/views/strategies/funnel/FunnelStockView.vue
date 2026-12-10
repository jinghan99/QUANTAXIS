<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import KlineChart from '../../../shared/components/KlineChart.vue'
import FunnelAdvicePanel from '../../../components/strategies/funnel/FunnelAdvicePanel.vue'
import {
  getStockBars, getStockSignals, getStockSnapshot, getStockSummary,
  type FunnelBars, type FunnelSignalRow, type FunnelSnapshot, type FunnelStockSummary,
} from '../../../api/strategies/funnel'
import { errorMessage } from '../../../shared/api/client'
import { changeClass, formatDateTime, formatNumber, formatPercent, formatSigned } from '../../../shared/utils/format'
import type { Bar } from '../../../api/market'

const route = useRoute()
const router = useRouter()
const securityId = computed(() => String(route.params.security ?? ''))
const requestedRun = computed(() => (route.query.run ? String(route.query.run) : undefined))
const summary = ref<FunnelStockSummary | null>(null)
const bars = ref<FunnelBars | null>(null)
const signals = ref<FunnelSignalRow[]>([])
const snapshot = ref<FunnelSnapshot | null>(null)
const selectedRun = ref<string | undefined>(requestedRun.value)
const runError = ref<string | null>(null)
const adjustment = ref<'qfq' | 'raw'>('qfq')
const period = ref<'1d' | '1w'>('1d')
const loading = ref(false)
const error = ref<string | null>(null)

function resampleWeekly(rows: Bar[]): Bar[] {
  const groups = new Map<string, Bar>()
  for (const bar of rows) {
    const date = new Date(`${bar.date}T00:00:00Z`)
    const day = date.getUTCDay()
    const monday = new Date(date)
    monday.setUTCDate(date.getUTCDate() - (day === 0 ? 6 : day - 1))
    const key = monday.toISOString().slice(0, 10)
    const current = groups.get(key)
    if (!current) {
      groups.set(key, { ...bar })
    } else {
      current.date = bar.date
      current.high = Math.max(current.high, bar.high)
      current.low = Math.min(current.low, bar.low)
      current.close = bar.close
      current.vol += bar.vol
      current.amount += bar.amount
    }
  }
  return [...groups.values()]
}

const dailyBars = computed<Bar[]>(() => (bars.value?.bars ?? []).map(bar => ({
  date: bar.date, open: bar.open, high: bar.high, low: bar.low, close: bar.close,
  vol: bar.volume, amount: bar.amount, adj: bar.adj ?? undefined,
})))
const chartBars = computed(() => period.value === '1w' ? resampleWeekly(dailyBars.value) : dailyBars.value)
const latest = computed(() => dailyBars.value.at(-1) ?? null)
const quote = computed(() => summary.value?.quote ?? null)
const candidate = computed(() => snapshot.value?.candidate ?? summary.value?.candidate ?? null)
const change = computed(() => {
  const value = quote.value?.pct_change
  return typeof value === 'number' ? value / 100 : null
})
const plan = computed(() => (candidate.value?.details?.adjusted_price_plan ?? {}) as Record<string, number | null>)
const modelVersion = computed(() => String(
  (candidate.value?.details?.model_version ?? summary.value?.strategy?.model_version ?? '—')))
const parameterVersion = computed(() => String(
  (snapshot.value?.run.parameter_version ?? summary.value?.strategy?.parameter_version ?? '—')))

async function selectRun(runId: string | undefined): Promise<void> {
  selectedRun.value = runId
  runError.value = null
  try {
    const [summaryPayload, barsPayload] = await Promise.all([
      getStockSummary(securityId.value, runId),
      getStockBars(securityId.value, { adjustment: adjustment.value, limit: 400, runId }),
    ])
    summary.value = summaryPayload
    bars.value = barsPayload
    snapshot.value = runId ? await getStockSnapshot(securityId.value, runId) : null
  } catch (cause) {
    // 某个运行可能没有该标的的快照：局部提示并保留时间线，不把整页打成错误
    summary.value = null
    bars.value = null
    snapshot.value = null
    runError.value = errorMessage(cause)
    ElMessage.warning(`该运行没有该证券的快照：${errorMessage(cause)}`)
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    signals.value = await getStockSignals(securityId.value, { limit: 100 })
    // 从指定/最新运行开始，逐个回退到有快照的运行（最多 6 个），避免整页空白
    const candidates: Array<string | undefined> = [
      requestedRun.value,
      selectedRun.value,
      ...signals.value.map(row => row.run_id).filter(Boolean).reverse(),
    ]
    const seen = new Set<string>()
    let chosen = false
    for (const runId of candidates) {
      if (!runId || seen.has(runId)) continue
      seen.add(runId)
      await selectRun(runId)
      if (!runError.value) { chosen = true; break }
      if (seen.size >= 6) break
    }
    if (!chosen && !selectedRun.value) await selectRun(undefined)
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

async function reloadBars(): Promise<void> {
  try {
    bars.value = await getStockBars(securityId.value, {
      adjustment: adjustment.value, limit: 400, runId: selectedRun.value,
    })
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

function back(): void {
  if (selectedRun.value) void router.push(`/strategies/funnel/runs/${selectedRun.value}`)
  else void router.push('/strategies/funnel')
}

function signalClass(signal?: string | null): string {
  if (signal === 'buy') return 'up'
  if (signal === 'watch') return 'flat'
  return 'muted'
}

watch(adjustment, reloadBars)
onMounted(load)
</script>

<template>
  <div class="page stock-page">
    <div class="spread stock-head">
      <div class="stock-identity">
        <span class="eyebrow">FUNNEL STOCK · {{ summary?.as_of_date || '—' }}</span>
        <h1>{{ summary?.name || securityId }}</h1>
        <p class="muted">
          <span class="mono">{{ securityId }}</span>
          · 快照 <span class="mono">{{ bars?.snapshot_id?.slice(0, 10) || '—' }}</span>
          · 目标 {{ summary?.target_date || '—' }}
        </p>
        <div class="price-line">
          <strong class="mono">{{ quote?.raw_close == null ? '—' : `¥${formatNumber(quote.raw_close, 2)}` }}</strong>
          <span class="mono" :class="changeClass(change)">{{ change == null ? '—' : formatPercent(change) }}</span>
          <span class="muted mono">{{ quote?.observed_date || '—' }}</span>
        </div>
      </div>
      <div class="row stock-actions">
        <span class="badge" :class="signalClass(candidate?.signal)">
          {{ (candidate?.signal || 'NO SIGNAL').toUpperCase() }}
        </span>
        <el-radio-group v-model="adjustment" size="small">
          <el-radio-button value="qfq">前复权</el-radio-button>
          <el-radio-button value="raw">不复权</el-radio-button>
        </el-radio-group>
        <el-button size="small" @click="back">返回扫描</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />
    <el-alert v-if="runError" type="warning" :closable="false" show-icon
              title="该运行没有该证券的快照，请在上方时间线选择其他运行"
              :description="runError" />

    <div class="grid grid-4">
      <StatCard label="未复权收盘" :value="quote?.raw_close == null ? '—' : formatNumber(quote.raw_close, 2)"
                :hint="quote?.source || 'TDX 快照'" tone="primary" />
      <StatCard label="日涨跌幅" :value="change == null ? '—' : formatPercent(change)"
                :tone="changeClass(change) === 'up' ? 'up' : changeClass(change) === 'down' ? 'down' : 'default'"
                hint="对比前一交易日" />
      <StatCard label="成交额" :value="quote?.amount_yi == null ? '—' : `${formatNumber(quote.amount_yi, 2)} 亿`"
                hint="快照日原始成交额" tone="info" />
      <StatCard label="前复权收盘" :value="quote?.qfq_close == null ? '—' : formatNumber(quote.qfq_close, 2)"
                :hint="`锚点 ${bars?.anchor || '—'}`" />
    </div>

    <FunnelAdvicePanel :security-id="securityId" :run-id="selectedRun" />

    <PanelCard title="K 线与策略指标"
               :subtitle="`${bars?.first_date || '—'} → ${bars?.last_date || '—'} · ${chartBars.length} 根`"
               :loading="loading" :empty="!chartBars.length" empty-text="该快照没有可用日线" @retry="reloadBars">
      <template #extra>
        <el-radio-group v-model="period" size="small">
          <el-radio-button value="1d">日线</el-radio-button>
          <el-radio-button value="1w">周线</el-radio-button>
        </el-radio-group>
      </template>
      <KlineChart :bars="chartBars" :height="540" advanced
                  indicator-key="funnel-stock"
                  :viewport-key="`${securityId}|${period}|${adjustment}|${bars?.snapshot_id ?? ''}`" />
      <div class="chart-footnote">
        <span class="muted">主图：蜡烛 / MA / BOLL · 副图：VOL / MACD / RSI / KDJ</span>
        <span class="mono muted">{{ bars?.adjustment === 'qfq' ? '前复权' : '未复权' }} · {{ bars?.algorithm || '—' }}</span>
      </div>
      <div v-if="bars?.warnings?.length" class="warn-line">数据提示：{{ bars.warnings.join('；') }}</div>
      <el-descriptions :column="3" border size="small" class="quality-grid">
        <el-descriptions-item label="快照">{{ bars?.snapshot_id || '—' }}</el-descriptions-item>
        <el-descriptions-item label="证券数">{{ bars?.snapshot_security_count ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="失败数">{{ bars?.snapshot_failed_count ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="完整 ≥200">{{ bars?.complete ? '是' : '否' }}</el-descriptions-item>
        <el-descriptions-item label="模型版本">{{ modelVersion }}</el-descriptions-item>
        <el-descriptions-item label="参数版本">{{ parameterVersion }}</el-descriptions-item>
      </el-descriptions>
    </PanelCard>

    <PanelCard title="漏斗历史时间线" :subtitle="`${signals.length} 条 buy/watch`"
               :loading="loading" :empty="!signals.length" empty-text="该证券暂无漏斗历史">
      <div class="timeline">
        <button v-for="row in signals" :key="row.run_id" type="button" class="timeline-card"
                :class="{ active: row.run_id === selectedRun }" @click="selectRun(row.run_id)">
          <span class="mono timeline-date">{{ row.as_of_date || '—' }}</span>
          <span class="badge" :class="signalClass(row.signal)">{{ (row.signal || '—').toUpperCase() }}</span>
          <strong class="mono">{{ formatNumber(row.scores?.total, 2) }}</strong>
          <span class="muted timeline-sector">{{ row.sector || '—' }}</span>
          <span class="mono muted">{{ row.run_id?.slice(0, 8) }}</span>
        </button>
      </div>
    </PanelCard>

    <div class="grid grid-2-1">
      <PanelCard title="扫描快照" :subtitle="snapshot ? `${snapshot.run.parameters.as_of_date} → ${snapshot.run.parameters.target_date}` : '—'"
                 :empty="!candidate" empty-text="该次运行没有该证券候选">
        <template v-if="candidate">
          <div class="snapshot-scores">
            <div v-for="item in [
              ['综合', candidate.scores?.total], ['概率', candidate.scores?.probability],
              ['宏观', candidate.scores?.macro], ['板块', candidate.scores?.sector],
              ['基本面', candidate.scores?.fundamental], ['技术', candidate.scores?.technical],
              ['执行', candidate.scores?.execution], ['潜力', candidate.scores?.potential],
            ]" :key="String(item[0])" class="snapshot-score">
              <span>{{ item[0] }}</span>
              <strong class="mono">{{ formatNumber(item[1], 2) }}</strong>
            </div>
          </div>
          <div class="plan-grid">
            <div><span class="eyebrow">计划入场</span><strong class="mono">{{ plan.entry_price == null ? '—' : formatNumber(plan.entry_price, 2) }}</strong></div>
            <div><span class="eyebrow">计划止损</span><strong class="mono down">{{ plan.stop_loss == null ? '—' : formatNumber(plan.stop_loss, 2) }}</strong></div>
            <div><span class="eyebrow">计划止盈</span><strong class="mono up">{{ plan.target_price == null ? '—' : formatNumber(plan.target_price, 2) }}</strong></div>
            <div><span class="eyebrow">扫描价</span><strong class="mono">{{ candidate.details?.raw_close == null ? '—' : formatNumber(candidate.details?.raw_close, 2) }}</strong></div>
          </div>
          <h4 class="sub-title">入选依据</h4>
          <ul class="reason-list">
            <li v-for="(reason, index) in candidate.reasons || []" :key="index">{{ reason }}</li>
          </ul>
          <h4 class="sub-title">数据血缘</h4>
          <div class="lineage-grid">
            <div><span>运行</span><strong class="mono">{{ snapshot?.run.run_id }}</strong></div>
            <div><span>状态</span><strong>{{ snapshot?.run.status }} / {{ snapshot?.run.phase }}</strong></div>
            <div><span>参数版本</span><strong class="mono">{{ snapshot?.run.parameter_version || '—' }}</strong></div>
            <div><span>参数 Hash</span><strong class="mono">{{ String(snapshot?.run.parameter_hash || '').slice(0, 16) || '—' }}…</strong></div>
            <div><span>模型版本</span><strong class="mono">{{ modelVersion }}</strong></div>
            <div><span>校准版本</span><strong class="mono">{{ candidate.details?.calibration_version || '—' }}</strong></div>
            <div><span>复权锚点</span><strong class="mono">{{ candidate.details?.adjustment_anchor || '—' }}</strong></div>
            <div><span>复权方法</span><strong class="mono">{{ candidate.details?.adjustment_method || '—' }}</strong></div>
          </div>
        </template>
      </PanelCard>

      <PanelCard title="数据约束" subtitle="不补造、不回退">
        <div class="constraint-list">
          <p>K 线来自扫描绑定的 <code>funnel_bars</code> 快照，不使用最新快照替代历史扫描。</p>
          <p>前复权价格仅供研究，不作为可成交价格。</p>
          <p>历史扫描价格不叠加到当前行情；不同复权锚点不混用。</p>
          <p>当前数据层仅有日线，小时线不提供；周线由日线重采样并在页面标记。</p>
          <p>缺少 bar、模型版本或参数版本时显示 <code>—</code>，不填 0 或假值。</p>
        </div>
        <div class="model-chip">
          <span class="eyebrow">该扫描使用的模型</span>
          <strong class="mono">{{ modelVersion }}</strong>
          <span class="muted">训练截止 {{ summary?.as_of_date || '—' }} · 研究模式</span>
        </div>
      </PanelCard>
    </div>
  </div>
</template>

<style scoped>
.stock-page h1 { margin: 6px 0 4px; font-size: 26px; letter-spacing: -.02em; }
.stock-page p { margin: 0; font-size: 12px; }
.stock-head { align-items: flex-start; }
.stock-identity { min-width: 0; }
.price-line { display: flex; align-items: baseline; gap: 12px; margin-top: 10px; flex-wrap: wrap; }
.price-line strong { font-size: 30px; line-height: 1; }
.price-line span { font-size: 13px; }
.stock-actions { flex-wrap: wrap; justify-content: flex-end; }
.chart-footnote { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-top: 8px; font-size: 10.5px; }
.warn-line { margin-top: 8px; font-size: 11px; color: var(--color-warning); }
.quality-grid { margin-top: 12px; }
.timeline { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 4px; }
.timeline-card { flex: 0 0 auto; min-width: 138px; display: flex; flex-direction: column; align-items: flex-start; gap: 5px; padding: 10px 12px; border: 1px solid var(--border-color); border-radius: var(--radius-sm); background: var(--bg-surface); color: var(--text-primary); text-align: left; cursor: pointer; }
.timeline-card:hover { border-color: var(--border-strong); background: var(--bg-hover); }
.timeline-card.active { border-color: var(--color-primary); box-shadow: 0 0 0 1px color-mix(in srgb, var(--color-primary) 30%, transparent); }
.timeline-date { font-size: 11px; color: var(--text-secondary); }
.timeline-sector { font-size: 10.5px; max-width: 120px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.snapshot-scores { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.snapshot-score { display: flex; flex-direction: column; gap: 4px; padding: 9px 10px; border: 1px solid var(--border-color); border-radius: var(--radius-sm); background: var(--bg-surface); }
.snapshot-score span { font-size: 10px; color: var(--text-muted); text-transform: uppercase; letter-spacing: .06em; }
.snapshot-score strong { font-size: 17px; }
.plan-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-top: 12px; }
.plan-grid > div { display: flex; flex-direction: column; gap: 4px; padding: 9px 10px; border: 1px solid var(--border-color); border-radius: var(--radius-sm); background: var(--bg-surface); }
.plan-grid strong { font-size: 15px; }
.sub-title { margin: 18px 0 8px; font-size: 11px; text-transform: uppercase; letter-spacing: .08em; color: var(--text-secondary); }
.reason-list { margin: 0; padding-left: 16px; color: var(--text-secondary); font-size: 11.5px; line-height: 1.7; }
.lineage-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0; border: 1px solid var(--border-color); border-radius: var(--radius-sm); overflow: hidden; }
.lineage-grid > div { display: flex; flex-direction: column; gap: 3px; padding: 8px 10px; border-bottom: 1px solid var(--border-color); }
.lineage-grid > div:nth-child(odd) { border-right: 1px solid var(--border-color); }
.lineage-grid span { font-size: 10px; color: var(--text-muted); }
.lineage-grid strong { font-size: 11px; overflow-wrap: anywhere; }
.constraint-list p { margin: 0 0 9px; color: var(--text-secondary); font-size: 11.5px; line-height: 1.65; }
.constraint-list code { color: var(--color-primary); }
.model-chip { display: flex; flex-direction: column; gap: 4px; margin-top: 14px; padding: 10px 12px; border: 1px solid var(--border-color); border-radius: var(--radius-sm); background: var(--bg-surface); }
.model-chip strong { font-size: 12px; overflow-wrap: anywhere; }
.model-chip span:last-child { font-size: 10.5px; }
@media (max-width: 900px) {
  .snapshot-scores, .plan-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .stock-actions { justify-content: flex-start; }
}
</style>
