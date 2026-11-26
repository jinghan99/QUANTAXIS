<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import {
  cancelRun, createRun, getBacktestSummary, getDefaults, getPreflight, listModels, listRuns,
  type BacktestSummary, type FunnelPreflight, type FunnelRun,
} from '../../../api/strategies/funnel'
import { ApiError, errorMessage } from '../../../shared/api/client'
import { formatDateTime, formatDuration, formatNumber } from '../../../shared/utils/format'
import { todayIsoShanghai } from '../../../shared/utils/dates'

const router = useRouter()
const asOf = ref('')
const target = ref('')
const budget = ref('100000')
const parameterVersion = ref('')
const activeModel = ref('')
const runs = ref<FunnelRun[]>([])
const preflight = ref<FunnelPreflight | null>(null)
const backtest = ref<BacktestSummary | null>(null)
const backtestLoading = ref(false)
const backtestError = ref<string | null>(null)
const loading = ref(false)
const submitting = ref(false)
const preflightLoading = ref(false)
const error = ref<string | null>(null)
let timer: number | null = null

const activeRun = computed(() => runs.value.find(run => ['pending', 'running'].includes(run.status)) ?? null)
const latestRun = computed(() => runs.value[0] ?? null)
const activeSignalCounts = computed(() => activeRun.value?.signal_counts ?? latestRun.value?.signal_counts ?? {})
const componentLabels: Record<string, string> = {
  funnel_bar_snapshot: '行情快照',
  funnel_qfq_bars: '前复权日线',
  funnel_raw_bars: '未复权日线',
  funnel_board_membership: '板块成员',
  funnel_benchmark: '基准行情',
  funnel_financial_reports: '财务报告',
  board_flow_snapshot: '板块资金流',
  xgb_model_runtime: 'XGB 模型',
}
const componentStatusLabels: Record<string, string> = {
  stored: '已存储', available: '可用', unavailable: '不可用', missing: '缺失',
}
function componentLabel(value: string): string { return componentLabels[value] || value }
function componentStatusLabel(value: string): string { return componentStatusLabels[value] || value }
const snapshotComponent = computed(() =>
  preflight.value?.components?.find(item => item.component === 'funnel_bar_snapshot'))
const qfqComponent = computed(() =>
  preflight.value?.components?.find(item => item.component === 'funnel_qfq_bars'))

async function loadRuns(): Promise<void> {
  try {
    runs.value = await listRuns()
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

async function loadBacktest(): Promise<void> {
  backtestLoading.value = true
  try {
    backtest.value = await getBacktestSummary({})
    backtestError.value = null
  } catch (cause) {
    backtestError.value = errorMessage(cause)
  } finally {
    backtestLoading.value = false
  }
}

function signalLabel(value: string): string {
  return ({ buy: '买入', watch: '观察', all: '全部' } as Record<string, string>)[value] || value
}

function percentValue(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : `${formatNumber(value * 100, 2)}%`
}

function disabledDate(value: Date): boolean {
  const pad = (part: number) => String(part).padStart(2, '0')
  const iso = `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`
  return iso > todayIsoShanghai()
}

async function boot(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const defaults = await getDefaults()
    if (!asOf.value) asOf.value = defaults.as_of_date || todayIsoShanghai()
    if (!target.value) target.value = defaults.latest_trade_date || todayIsoShanghai()
    parameterVersion.value = defaults.parameter_version || ''
    await loadRuns()
    parameterVersion.value = runs.value[0]?.parameter_version || parameterVersion.value
    try { activeModel.value = (await listModels()).active?.model_version || '' } catch { activeModel.value = '' }
    await loadBacktest()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

async function runPreflight(): Promise<void> {
  if (!asOf.value) return
  preflightLoading.value = true
  try {
    preflight.value = await getPreflight(asOf.value)
    ElMessage[preflight.value.ready ? 'success' : 'warning'](
      preflight.value.ready ? '数据预检通过，可以发起研究扫描。'
        : `预检未通过：${(preflight.value.blocking_reasons ?? []).join('；')}`)
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    preflightLoading.value = false
  }
}

async function submit(): Promise<void> {
  if (!asOf.value || !target.value) {
    ElMessage.warning('请填写行情截止日期与目标观察日期。')
    return
  }
  if (target.value <= asOf.value) {
    ElMessage.warning('目标观察日期必须晚于行情截止日期。')
    return
  }
  submitting.value = true
  try {
    const task = await createRun({ as_of_date: asOf.value, target_date: target.value, budget_yuan: budget.value })
    ElMessage.success('扫描请求已受理，正在打开详情。')
    await router.push(`/strategies/funnel/runs/${task.run_id}`)
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 409) {
      await loadRuns()
      const current = activeRun.value
      ElMessage.warning(current ? '已有扫描正在进行，正在打开当前运行。' : '已有扫描正在进行，请刷新后查看当前运行。')
      if (current) await router.push(`/strategies/funnel/runs/${current.run_id}`)
    } else {
      ElMessage.error(errorMessage(cause))
    }
  } finally {
    submitting.value = false
  }
}

function openRun(run: FunnelRun): void {
  void router.push(`/strategies/funnel/runs/${run.run_id}`)
}

async function cancel(): Promise<void> {
  if (!activeRun.value) return
  try {
    await cancelRun(activeRun.value.run_id)
    ElMessage.success('取消请求已受理。')
    await loadRuns()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  }
}

function runProgress(run: FunnelRun): number {
  const total = Math.max(Number(run.total) || 0, 1)
  return Math.min(100, Math.round(((Number(run.processed) || 0) / total) * 100))
}

function counts(run: FunnelRun): Record<string, number> {
  return run.signal_counts ?? (run as { result?: { signal_counts?: Record<string, number> } }).result?.signal_counts ?? {}
}

onMounted(() => {
  void boot()
  // Keep the history fresh even after a run finishes; 15 s is bounded and
  // reads only the recent-20 summary endpoint.
  timer = window.setInterval(() => { void loadRuns() }, 15000)
})
onBeforeUnmount(() => { if (timer) window.clearInterval(timer) })
</script>

<template>
  <div class="page">
    <div class="spread strategy-head">
      <div>
        <span class="eyebrow">FUNNEL RESEARCH · 研究阶段</span>
        <h1>漏斗选股</h1>
        <p class="muted">使用截止日已完成的行情与显式快照；BUY / WATCH 均为研究信号，不构成交易授权。</p>
      </div>
      <div class="row">
        <el-button size="small" @click="router.push('/strategies/funnel/positions')">回测持仓</el-button>
        <el-button size="small" @click="router.push('/strategies/funnel/models')">模型版本</el-button>
        <el-button size="small" @click="router.push('/market')">行情数据</el-button>
        <el-button size="small" :loading="loading" @click="boot">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />
    <el-alert v-if="activeRun" type="info" :closable="false" show-icon
              :title="`扫描进行中：${activeRun.run_id.slice(0, 8)} · ${activeRun.phase || activeRun.status}`">
      <div class="row active-run-row">
        <span class="mono muted">{{ activeRun.processed || 0 }} / {{ activeRun.total || 0 }}</span>
        <el-button size="small" type="primary" plain @click="openRun(activeRun)">查看运行日志</el-button>
      </div>
    </el-alert>

    <PanelCard title="发起扫描" subtitle="使用截止日已完成的行情" :loading="loading && !asOf">
      <div class="scan-form">
        <label class="field">
          <span class="eyebrow">行情截止日期</span>
          <el-date-picker v-model="asOf" type="date" value-format="YYYY-MM-DD"
                          :disabled-date="disabledDate" size="small" style="width: 150px" />
        </label>
        <label class="field">
          <span class="eyebrow">目标观察日期</span>
          <el-date-picker v-model="target" type="date" value-format="YYYY-MM-DD"
                          :disabled-date="disabledDate" size="small" style="width: 150px" />
        </label>
        <label class="field">
          <span class="eyebrow">研究预算（元）</span>
          <el-input v-model="budget" size="small" style="width: 150px" />
        </label>
        <div class="row form-actions">
          <el-button size="small" :loading="preflightLoading" @click="runPreflight">预检数据</el-button>
          <el-button size="small" type="primary" :loading="submitting" @click="submit">开始漏斗扫描</el-button>
          <el-button size="small" type="danger" plain :disabled="!activeRun" @click="cancel">取消扫描</el-button>
        </div>
      </div>
      <p class="muted note">
        <strong>参数版本：</strong><span class="version-text">{{ parameterVersion || '—' }}</span>
        · <strong>模型：</strong><span class="version-text">{{ activeModel || '—' }}</span>
        · 目标日期不是收益预测；复权价格规划不作为可成交价格。
      </p>
    </PanelCard>

    <div class="grid grid-4">
      <StatCard label="快照证券数" :value="formatNumber(preflight?.raw_securities_observed ?? snapshotComponent?.security_count ?? snapshotComponent?.count, 0)"
                hint="预检结果 · 行情快照" tone="primary" />
      <StatCard label="快照状态"
                :value="snapshotComponent ? componentStatusLabel(snapshotComponent.status) : '未预检'"
                :tone="['available', 'stored'].includes(snapshotComponent?.status || '') ? 'down' : 'warning'"
                :hint="snapshotComponent ? '预检结果 · 行情快照' : '需要先预检'" />
      <StatCard label="QFQ 样本日" :value="qfqComponent?.sample_date || '—'" hint="前复权样本" tone="info" />
      <StatCard label="最近候选" :value="formatNumber((activeSignalCounts.buy ?? 0) + (activeSignalCounts.watch ?? 0), 0)"
                hint="买入 + 观察" tone="up" />
    </div>

    <PanelCard title="数据与因子预检" subtitle="显式不可用优先"
               :empty="!preflight" empty-text="填写截止日期后点击「预检数据」">
      <el-alert v-if="preflight" :type="preflight.ready ? 'success' : 'warning'" :closable="false" show-icon
                :title="preflight.ready ? '预检通过' : '预检未通过'"
                :description="(preflight.blocking_reasons ?? []).map(componentLabel).join('；') || undefined" class="preflight-alert" />
      <ul v-if="preflight?.components?.length" class="component-list">
        <li v-for="item in preflight.components" :key="item.component" class="component-item">
          <div>
            <strong>{{ componentLabel(item.component) }}</strong><span class="component-code mono">{{ item.component }}</span>
            <p v-if="item.reason" class="muted">{{ item.reason }}</p>
          </div>
          <StatusTag :status="['available', 'stored'].includes(item.status) ? 'completed' : 'unavailable'"
                     :label="`${componentStatusLabel(item.status)}${item.count !== undefined ? ` · ${item.count}` : ''}`" />
        </li>
      </ul>
    </PanelCard>

    <PanelCard title="前向回测统计" subtitle="完整运行 · T+1 入场 · 15bp 成本" :loading="backtestLoading">
      <template #extra>
        <el-button size="small" @click="loadBacktest">刷新统计</el-button>
      </template>
      <el-alert v-if="backtestError" type="warning" :closable="false" show-icon :title="backtestError" />
      <div v-if="backtest?.groups.length" class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr><th>信号</th><th>周期</th><th>样本</th><th>胜率</th><th>平均净收益</th><th>中位数</th><th>盈亏比</th><th>超额胜率</th></tr>
          </thead>
          <tbody>
            <tr v-for="group in backtest.groups" :key="`${group.signal}-${group.horizon}`">
              <td>{{ signalLabel(group.signal) }}</td>
              <td class="mono">{{ group.horizon }} 日</td>
              <td class="mono">{{ group.n }}</td>
              <td class="mono">{{ percentValue(group.win_rate) }}</td>
              <td class="mono">{{ percentValue(group.average_net_return) }}</td>
              <td class="mono">{{ percentValue(group.median_net_return) }}</td>
              <td class="mono">{{ group.profit_factor ?? '—' }}</td>
              <td class="mono">{{ percentValue(group.excess_win_rate) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="muted backtest-empty">暂无成熟样本；待后续交易日行情到达后刷新。</div>
      <p v-if="backtest && Object.keys(backtest.pending).length" class="muted">
        待成熟/跳过：
        <span v-for="(count, status) in backtest.pending" :key="status">{{ status }}={{ count }} </span>
      </p>
    </PanelCard>

    <PanelCard title="扫描记录" :subtitle="`${runs.length} 条`" flush
               :empty="!runs.length" empty-text="暂无扫描记录，发起一次扫描后会出现在这里">
      <div class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr><th>截止日</th><th>目标日</th><th>状态</th><th>进度</th><th>买入 / 观察 / 跳过</th><th>耗时</th><th>创建时间</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="run in runs" :key="run.run_id" class="clickable"
                @click="openRun(run)">
              <td class="mono">{{ run.parameters.as_of_date }}</td>
              <td class="mono">{{ run.parameters.target_date }}</td>
              <td><StatusTag :status="run.status" /></td>
              <td class="progress-cell">
                <el-progress :percentage="runProgress(run)" :stroke-width="6" :show-text="false" />
                <span class="mono progress-text">{{ run.processed || 0 }} / {{ run.total || 0 }}</span>
              </td>
              <td class="mono">
                <span class="up">{{ counts(run).buy ?? 0 }}</span> /
                <span class="flat">{{ counts(run).watch ?? 0 }}</span> /
                <span class="muted">{{ counts(run).skip ?? 0 }}</span>
              </td>
              <td class="mono muted">{{ formatDuration(run.created_at, run.finished_at) }}</td>
              <td class="mono muted">{{ formatDateTime(run.created_at) }}</td>
              <td>
                <el-button size="small" text type="primary" @click.stop="openRun(run)">查看日志</el-button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>
  </div>
</template>

<style scoped>
.strategy-head h1 {
  margin: 6px 0 6px;
  font-size: 24px;
}

.strategy-head p {
  margin: 0;
  font-size: 12px;
}

.scan-form {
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

.form-actions {
  margin-left: auto;
}

.note {
  margin: 12px 0 0;
  font-size: 11px;
  line-height: 1.8;
}

.version-text {
  display: inline-block;
  max-width: 62%;
  overflow: hidden;
  text-overflow: ellipsis;
  vertical-align: bottom;
  white-space: nowrap;
}

.preflight-alert {
  margin-bottom: 12px;
}

.component-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.component-code { display: block; color: var(--text-muted); font-size: 10px; margin-top: 2px; }
.component-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 0;
  border-top: 1px solid var(--border-color);
}

.component-item strong {
  font-size: 12px;
}

.component-item p {
  margin: 2px 0 0;
  font-size: 11px;
}

.clickable {
  cursor: pointer;
}

.active-run-row {
  margin-top: 6px;
  justify-content: flex-start;
}

.backtest-empty {
  padding: 18px 0;
  font-size: 12px;
}

.progress-cell {
  min-width: 120px;
}

.progress-text {
  display: block;
  font-size: 10px;
  color: var(--text-muted);
  margin-top: 2px;
}

@media (max-width: 640px) {
  .strategy-head h1 {
    font-size: 20px;
  }

  .form-actions {
    margin-left: 0;
  }
}
</style>
