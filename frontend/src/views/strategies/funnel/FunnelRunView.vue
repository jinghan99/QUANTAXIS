<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import {
  cancelPaperPosition, cancelRun, createPaperPosition, getBacktestSummary, getCandidates,
  getLogs, getPitAudit, getRun, listPaperAccounts, listPaperPositions, refreshBacktest,
  refreshHeldBars,
  type BacktestSummary, type FunnelCandidate, type FunnelLogItem, type FunnelRun,
  type PaperAccount, type PaperPositionTask, type PitAudit,
} from '../../../api/strategies/funnel'
import { errorMessage } from '../../../shared/api/client'
import { formatDateTime, formatDuration, formatNumber } from '../../../shared/utils/format'

const route = useRoute()
const router = useRouter()
const runId = computed(() => String(route.params.id ?? ''))
const run = ref<FunnelRun | null>(null)
const candidates = ref<FunnelCandidate[]>([])
const total = ref(0)
const logs = ref<FunnelLogItem[]>([])
const logCursor = ref(0)
const backtest = ref<BacktestSummary | null>(null)
const backtestLoading = ref(false)
const backtestError = ref<string | null>(null)
const pit = ref<PitAudit | null>(null)
const pitLoading = ref(false)
const paperTasks = ref<PaperPositionTask[]>([])
const paperAccounts = ref<PaperAccount[]>([])
const paperLoading = ref(false)
const paperError = ref<string | null>(null)
const positionDialog = ref(false)
const positionTarget = ref<FunnelCandidate | null>(null)
const positionQuantity = ref<number | null>(null)
const creatingPosition = ref(false)
const refreshingBars = ref(false)
const paperAccount = computed(() =>
  paperAccounts.value.find(item => item.account_cookie === 'funnel_paper') ?? null)
const loading = ref(false)
const error = ref<string | null>(null)
const signal = ref('buy')
const sort = ref('rank')
let defaultSignalApplied = false
const query = ref('')
const page = ref(1)
const pageSize = 50
let timer: number | null = null

const signalCounts = computed<Record<string, number>>(() => {
  const result = run.value?.result as Record<string, unknown> | undefined
  return (run.value?.signal_counts ?? result?.signal_counts ?? {}) as Record<string, number>
})
const signalTabs = computed(() => [
  { value: 'buy', label: '买入候选', count: signalCounts.value.buy ?? 0 },
  { value: 'watch', label: '观察候选', count: signalCounts.value.watch ?? 0 },
])
const modelVersion = computed(() => String((run.value?.result as Record<string, unknown> | undefined)?.model_version ?? ''))
const calibrationVersion = computed(() => String((run.value?.result as Record<string, unknown> | undefined)?.calibration_version ?? ''))
const running = computed(() => ['pending', 'running'].includes(run.value?.status ?? ''))
const progress = computed(() => {
  const item = run.value
  if (!item) return 0
  const totalCount = Math.max(Number(item.total) || 0, 1)
  return Math.min(100, Math.round(((Number(item.processed) || 0) / totalCount) * 100))
})

async function loadRun(): Promise<void> {
  try {
    run.value = await getRun(runId.value)
    error.value = null
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

async function loadCandidates(): Promise<void> {
  try {
    const payload = await getCandidates(runId.value, {
      offset: (page.value - 1) * pageSize, limit: pageSize,
      signal: signal.value, sort: sort.value, q: query.value.trim(),
    })
    candidates.value = payload.items
    total.value = payload.total
    error.value = null
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

async function pollLogs(): Promise<void> {
  try {
    const payload = await getLogs(runId.value, logCursor.value, 300)
    if (payload.items.length) {
      logs.value = [...logs.value, ...payload.items].slice(-800)
      logCursor.value = payload.next
    }
    if (running.value) {
      await loadRun()
      if (!running.value) await loadCandidates()
    }
  } catch {
    // Keep the last visible log batch; the run panel shows the authoritative status.
  }
}

async function loadBacktest(): Promise<void> {
  backtestLoading.value = true
  try {
    backtest.value = await getBacktestSummary({ run_id: runId.value })
    backtestError.value = null
  } catch (cause) {
    backtestError.value = errorMessage(cause)
  } finally {
    backtestLoading.value = false
  }
}

async function loadPaperPositions(): Promise<void> {
  paperLoading.value = true
  try {
    paperTasks.value = await listPaperPositions(runId.value)
    paperError.value = null
  } catch (cause) {
    paperError.value = errorMessage(cause)
  } finally {
    paperLoading.value = false
  }
}

async function openPositionDialog(item: FunnelCandidate): Promise<void> {
  positionTarget.value = item
  positionQuantity.value = null
  positionDialog.value = true
  if (!paperAccounts.value.length) {
    try { paperAccounts.value = await listPaperAccounts() } catch { paperAccounts.value = [] }
  }
}

function canAddPosition(item: FunnelCandidate): boolean {
  return ['buy', 'watch'].includes(item.signal || '')
    && Boolean((item.details as Record<string, unknown> | undefined)?.adjusted_price_plan)
}

function pricePlan(item: FunnelCandidate): Record<string, number> {
  return ((item.details as Record<string, unknown> | undefined)?.adjusted_price_plan || {}) as Record<string, number>
}

async function submitPosition(): Promise<void> {
  if (!positionTarget.value) return
  creatingPosition.value = true
  try {
    const task = await createPaperPosition({
      run_id: runId.value, security_id: positionTarget.value.security_id,
      account_cookie: 'funnel_paper',
      ...(positionQuantity.value ? { quantity: positionQuantity.value } : {}),
    })
    ElMessage.success(`已加入 funnel_paper：${task.quantity} 股，状态 ${task.status}。`)
    positionDialog.value = false
    await Promise.all([loadPaperPositions(), listPaperAccounts().then(rows => { paperAccounts.value = rows })])
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    creatingPosition.value = false
  }
}

async function cancelTask(task: PaperPositionTask): Promise<void> {
  try {
    await cancelPaperPosition(task.task_id)
    ElMessage.success('任务已取消。')
    await loadPaperPositions()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  }
}

function taskStatusLabel(value: string): string {
  return ({
    pending_entry: '待成交', open: '持仓中', closed: '已结束',
    cancelled: '已取消', expired: '已过期', rejected: '已拒绝',
  } as Record<string, string>)[value] || value
}

async function refreshTaskBars(): Promise<void> {
  refreshingBars.value = true
  try {
    const result = await refreshHeldBars()
    ElMessage.success(`持仓 K 线刷新已提交：${(result.submitted as unknown[] | undefined)?.length ?? 0} 个周期。`)
    await loadPaperPositions()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    refreshingBars.value = false
  }
}

async function loadPit(): Promise<void> {
  pitLoading.value = true
  try {
    pit.value = await getPitAudit(runId.value)
  } catch {
    pit.value = null
  } finally {
    pitLoading.value = false
  }
}

async function refreshBacktestStats(): Promise<void> {
  backtestLoading.value = true
  try {
    backtest.value = await refreshBacktest(runId.value)
    backtestError.value = null
    ElMessage.success('前向跟踪统计已刷新。')
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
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

async function boot(): Promise<void> {
  loading.value = true
  error.value = null
  candidates.value = []
  logs.value = []
  logCursor.value = 0
  page.value = 1
  try {
    await loadRun()
    applyDefaultSignal()
    await Promise.all([loadCandidates(), pollLogs(), loadBacktest(), loadPit(),
                       loadPaperPositions()])
  } finally {
    loading.value = false
  }
}

function applyDefaultSignal(): void {
  if (defaultSignalApplied) return
  defaultSignalApplied = true
  const counts = signalCounts.value
  // A completed scan with no buy signal must not look like an empty result.
  if ((counts.buy ?? 0) === 0 && (counts.watch ?? 0) > 0) signal.value = 'watch'
}

async function cancel(): Promise<void> {
  try {
    await cancelRun(runId.value)
    ElMessage.success('取消请求已受理。')
    await loadRun()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  }
}

function openStock(item: FunnelCandidate): void {
  void router.push({ path: `/strategies/funnel/stocks/${item.security_id}`, query: { run: runId.value } })
}

function changePage(value: number): void {
  page.value = value
  void loadCandidates()
}

function scrollToLogs(): void {
  document.getElementById('run-logs')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function changeSignal(value: string): void {
  if (signal.value === value) return
  signal.value = value
  page.value = 1
  error.value = null
  void loadCandidates()
}

watch(sort, () => { page.value = 1; void loadCandidates() })

onMounted(() => {
  void boot()
  timer = window.setInterval(() => { void pollLogs() }, 5000)
})
onBeforeUnmount(() => { if (timer) window.clearInterval(timer) })
</script>

<template>
  <div class="page">
    <div class="spread">
      <div>
        <span class="eyebrow">FUNNEL RUN</span>
        <h1 class="mono run-title">{{ runId.slice(0, 12) }}…</h1>
        <p class="muted" v-if="run">
          {{ run.parameters.as_of_date }} → {{ run.parameters.target_date }}
          · 预算 {{ formatNumber(run.parameters.budget_yuan, 0) }} 元
          · {{ run.parameter_version || 'legacy' }}
        </p>
        <p class="muted mono model-line" v-if="modelVersion">模型 {{ modelVersion }} · 校准 {{ calibrationVersion || '—' }}</p>
      </div>
      <div class="row">
        <StatusTag v-if="run" :status="run.status" />
        <el-button size="small" @click="scrollToLogs">运行日志</el-button>
        <el-button size="small" @click="router.push('/strategies/funnel')">返回列表</el-button>
        <el-button size="small" type="danger" plain :disabled="!running" @click="cancel">取消</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error">
      <template #default><el-button size="small" @click="boot">重试</el-button></template>
    </el-alert>

    <div class="grid grid-4">
      <StatCard label="进度" :value="`${run?.processed || 0} / ${run?.total || 0}`" :loading="loading" tone="primary" />
      <StatCard label="候选" :value="formatNumber(total, 0)" hint="当前筛选" tone="up" />
      <StatCard label="耗时" :value="formatDuration(run?.created_at, run?.finished_at)" hint="创建 → 结束" />
      <StatCard label="阶段" :value="run?.phase || '—'" hint="后端任务阶段" tone="info" />
    </div>

    <div class="panel">
      <div class="panel-body">
        <el-progress :percentage="progress" :stroke-width="8"
                     :status="run?.status === 'failed' ? 'exception' : run?.status === 'completed' ? 'success' : undefined" />
      </div>
    </div>

    <PanelCard title="候选结果" :subtitle="`${total} 条`" :loading="loading" :empty="!candidates.length"
               empty-text="本次扫描暂无候选" flush>
      <template #extra>
        <div class="signal-tabs" role="tablist" aria-label="候选信号">
          <button v-for="tab in signalTabs" :key="tab.value" type="button" role="tab"
                  class="signal-tab" :class="{ active: signal === tab.value }"
                  :aria-selected="signal === tab.value" @click="changeSignal(tab.value)">
            {{ tab.label }} <b class="mono">{{ tab.count }}</b>
          </button>
        </div>
        <el-select v-model="sort" size="small" style="width: 110px">
          <el-option label="按排名" value="rank" />
          <el-option label="按得分" value="score" />
          <el-option label="按潜力" value="potential" />
        </el-select>
        <el-input v-model="query" size="small" placeholder="代码 / 板块" style="width: 140px"
                  @keyup.enter="changePage(1)" />
      </template>
      <div class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr>
              <th>#</th><th>证券</th><th>信号</th><th>总分</th><th>概率</th><th>行业</th>
              <th title="前复权（QFQ）计划价，非可成交价">建议入手价</th>
              <th title="前复权（QFQ）计划价，非可成交价">止损价</th>
              <th title="前复权（QFQ）计划价，非可成交价">止盈价</th>
              <th>状态</th><th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(item, index) in candidates" :key="item.security_id">
              <td class="muted">{{ (page - 1) * pageSize + index + 1 }}</td>
              <td><SecurityTag :security-id="item.security_id" :name="item.name"
                               target="funnel" :run="runId" /></td>
              <td>
                <span class="badge" :class="item.signal === 'buy' ? 'up' : item.signal === 'watch' ? 'flat' : 'muted'">
                  {{ (item.signal || '—').toUpperCase() }}
                </span>
              </td>
              <td class="mono">{{ formatNumber(item.scores?.total, 2) }}</td>
              <td class="mono">{{ item.scores?.probability !== null && item.scores?.probability !== undefined ? `${formatNumber(item.scores.probability, 1)}%` : '—' }}</td>
              <td class="muted">{{ item.sector || '—' }}</td>
              <td class="mono">{{ formatNumber(pricePlan(item).entry_price, 2) }}</td>
              <td class="mono">{{ formatNumber(pricePlan(item).stop_loss, 2) }}</td>
              <td class="mono">{{ formatNumber(pricePlan(item).target_price, 2) }}</td>
              <td class="muted">{{ item.status || '—' }}</td>
              <td class="candidate-actions">
                <el-button v-if="canAddPosition(item)" size="small" type="primary" plain
                           @click.stop="openPositionDialog(item)">加入回测持仓</el-button>
                <el-button size="small" text type="primary" @click="openStock(item)">详情 →</el-button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="muted plan-note">计划价为前复权（QFQ）研究口径，非可成交价；后端加入回测持仓时按复权比例换算。</p>
      <div class="pager">
        <el-pagination :current-page="page" :page-size="pageSize" :total="total"
                       layout="prev, pager, next" small @current-change="changePage" />
      </div>
    </PanelCard>

    <PanelCard title="回测持仓任务" subtitle="funnel_paper · 计划价限价入场 / 止盈限价 / 止损触发市价"
               :loading="paperLoading">
      <template #extra>
        <div class="row">
          <span class="muted mono" v-if="paperAccount">
            可用 {{ formatNumber(paperAccount.available, 2) }} / 权益 {{ formatNumber(paperAccount.balance, 2) }}
          </span>
          <el-button size="small" :loading="refreshingBars" @click="refreshTaskBars">刷新持仓K线</el-button>
        </div>
      </template>
      <el-alert v-if="paperError" type="warning" :closable="false" show-icon :title="paperError" />
      <div v-if="paperTasks.length" class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr><th>状态</th><th>证券</th><th>信号</th><th>数量</th><th>入场限价</th><th>止损</th><th>止盈</th><th>K线</th><th>成交</th><th>退出</th><th>已实现</th><th></th></tr>
          </thead>
          <tbody>
            <tr v-for="task in paperTasks" :key="task.task_id">
              <td>{{ taskStatusLabel(task.status) }}</td>
              <td class="mono">{{ task.security_id }} {{ task.name || '' }}</td>
              <td>{{ signalLabel(task.signal || '') }}</td>
              <td class="mono">{{ task.quantity }}</td>
              <td class="mono">{{ task.entry_limit ?? '—' }}</td>
              <td class="mono">{{ task.stop_price ?? '—' }}</td>
              <td class="mono">{{ task.target_price ?? '—' }}</td>
              <td class="mono">{{ task.last_bar_at || '—' }}</td>
              <td class="mono">{{ task.entry_date || '—' }} @ {{ task.entry_price ?? '—' }}</td>
              <td class="mono">{{ task.exit_date || '—' }} @ {{ task.exit_price ?? '—' }}</td>
              <td class="mono">{{ task.realized_pnl ?? '—' }}</td>
              <td>
                <el-button v-if="task.status === 'pending_entry'" size="small" text type="danger"
                           @click="cancelTask(task)">取消</el-button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="muted backtest-empty">暂无回测持仓任务。</div>
      <p class="muted backtest-note">
        持仓 K 线：15/30/60 分钟，盘中每 15 分钟更新；T+1；跌停/停牌不卖出；仅研究记账，不下真实单。
      </p>
    </PanelCard>

    <el-dialog v-model="positionDialog" title="加入回测持仓" width="540px">
      <div v-if="positionTarget" class="position-dialog">
        <p><strong>账户：</strong>funnel_paper（回测账户，初始 100,000 元）</p>
        <p><strong>证券：</strong>{{ positionTarget.security_id }} {{ positionTarget.name || '' }}
          · <strong>信号：</strong>{{ signalLabel(positionTarget.signal || '') }}</p>
        <p><strong>计划（QFQ）：</strong>
          入场 {{ pricePlan(positionTarget).entry_price ?? '—' }} /
          止损 {{ pricePlan(positionTarget).stop_loss ?? '—' }} /
          止盈 {{ pricePlan(positionTarget).target_price ?? '—' }}
        </p>
        <p class="muted">后端按 as_of 的 QFQ/RAW 比例换算可成交价；入场为次日起限价挂 3 日，止盈为限价，止损为触发市价。</p>
        <el-input-number v-model="positionQuantity" :min="100" :step="100"
                         placeholder="留空按风险 1% 自动计算" />
        <p class="muted">数量留空时按账户权益风险 1%、单票 20% 上限和可用资金自动计算；费用默认佣金 3bp/最低 5 元、卖出印花税 5bp。</p>
      </div>
      <template #footer>
        <el-button @click="positionDialog = false">取消</el-button>
        <el-button type="primary" :loading="creatingPosition" @click="submitPosition">确认加入</el-button>
      </template>
    </el-dialog>

    <PanelCard title="前向跟踪统计" subtitle="T+1 开盘买入 · 持有 N 个交易日收盘卖出"
               :loading="backtestLoading">
      <template #extra>
        <el-button size="small" :disabled="!pit?.ready"
                   :title="pit?.ready ? '重新计算前向跟踪统计' : '需严格 PIT 审计通过后才可刷新'"
                   @click="refreshBacktestStats">刷新统计</el-button>
      </template>
      <el-alert v-if="backtestError" type="warning" :closable="false" show-icon :title="backtestError" />
      <el-alert v-if="pit && pit.status === 'pending'" type="info" :closable="false" show-icon
                title="扫描仍在进行，严格 PIT 审计待完成。" />
      <el-alert v-else-if="pit && !pit.ready" type="error" :closable="false" show-icon
                :title="`严格 PIT 未通过：${(pit.blocking_reasons ?? []).join('；')}`" />
      <p v-else-if="pit?.ready" class="muted pit-ok">
        严格 PIT 审计通过 · {{ pit.as_of_date }} · 数据口径 {{ pit.data_mode }}
      </p>
      <p class="muted backtest-note">成本 15bp；仅统计已成熟信号；pending 表示行情未到，不按 0 收益计入。</p>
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

    <PanelCard id="run-logs" title="运行日志" subtitle="轮询追加" flush>
      <div class="log-box">
        <div v-if="!logs.length" class="muted log-empty">暂无日志</div>
        <div v-for="item in logs" :key="item.sequence" class="log-line" :class="item.level">
          <span class="mono log-seq">{{ item.sequence }}</span>
          <span class="mono log-time">{{ formatDateTime(item.created_at) }}</span>
          <span class="log-message">{{ item.message }}</span>
        </div>
      </div>
    </PanelCard>
  </div>
</template>

<style scoped>
.run-title {
  margin: 6px 0 4px;
  font-size: 20px;
}

.signal-tabs {
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}

.signal-tab {
  min-height: 26px;
  padding: 0 10px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
}

.signal-tab:hover { color: var(--text-primary); background: var(--bg-hover); }
.signal-tab.active { color: var(--color-primary); background: color-mix(in srgb, var(--color-primary) 14%, transparent); font-weight: 600; }
.signal-tab b { margin-left: 3px; font-size: 11px; }

.model-line {
  margin-top: 4px;
  font-size: 10.5px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding: 10px 12px;
  border-top: 1px solid var(--border-color);
}

.plan-note {
  margin: 0;
  padding: 8px 12px 0;
  font-size: 11px;
}

.backtest-note {
  margin: 4px 0 10px;
  font-size: 11px;
}

.candidate-actions {
  display: flex;
  gap: 4px;
  white-space: nowrap;
}

.position-dialog p {
  margin: 6px 0;
  font-size: 12px;
  line-height: 1.7;
}

.pit-ok {
  margin: 4px 0;
  font-size: 11px;
  color: var(--color-success, #52cfb1);
}

.backtest-empty {
  padding: 18px 0;
  font-size: 12px;
}

.log-box {
  max-height: 360px;
  overflow: auto;
  padding: 10px 14px;
  font-size: 12px;
}

.log-line {
  display: grid;
  grid-template-columns: 60px 140px 1fr;
  gap: 10px;
  padding: 3px 0;
  border-bottom: 1px solid rgba(45, 58, 79, 0.35);
  color: var(--text-secondary);
}

.log-line.error {
  color: var(--color-up);
}

.log-seq,
.log-time {
  color: var(--text-muted);
  font-size: 11px;
}

.log-message {
  overflow-wrap: anywhere;
}

.log-empty {
  padding: 20px;
  text-align: center;
  font-size: 12px;
}

@media (max-width: 640px) {
  .log-line {
    grid-template-columns: 44px 1fr;
  }

  .log-time {
    display: none;
  }
}
</style>
