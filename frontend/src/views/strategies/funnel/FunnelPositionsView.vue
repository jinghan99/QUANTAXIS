<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PanelCard from '../../../shared/components/PanelCard.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import { getDeskAccount, type DeskAccountDetail } from '../../../api/accounts'
import {
  cancelPaperPosition, listPaperAccounts, listPaperPositions,
  monitorPaperPositions, refreshHeldBars,
  type PaperAccount, type PaperPositionTask,
} from '../../../api/strategies/funnel'
import { errorMessage } from '../../../shared/api/client'
import { formatDateTime, formatNumber, formatPercent } from '../../../shared/utils/format'

const router = useRouter()
const ACCOUNT = 'funnel_paper'
const accounts = ref<PaperAccount[]>([])
const tasks = ref<PaperPositionTask[]>([])
const detail = ref<DeskAccountDetail | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const status = ref('all')
const busy = ref(false)
const decisionOpen = ref(false)
const decisionTask = ref<PaperPositionTask | null>(null)
const lastUpdated = ref<string | null>(null)
let timer: number | null = null

const account = computed(() => accounts.value.find(item => item.account_cookie === ACCOUNT) ?? null)
const filtered = computed(() => tasks.value.filter(item =>
  status.value === 'all' ? true : item.status === status.value))
const pending = computed(() => tasks.value.filter(item => item.status === 'pending_entry').length)
const openTasks = computed(() => tasks.value.filter(item => item.status === 'open').length)
const positions = computed(() => detail.value?.positions ?? [])

const STATUS_LABELS: Record<string, string> = {
  all: '全部', pending_entry: '待成交', open: '持仓中', closed: '已结束',
  cancelled: '已取消', expired: '已过期', rejected: '已拒绝',
}

function statusLabel(value: string): string {
  return STATUS_LABELS[value] || value
}

function statusTag(value: string): string {
  return ({
    pending_entry: 'queued', open: 'running', closed: 'completed',
    cancelled: 'cancelled', expired: 'failed', rejected: 'failed',
  } as Record<string, string>)[value] || value
}

function signalLabel(value: string | undefined): string {
  return ({ buy: '买入', watch: '观察' } as Record<string, string>)[value || ''] || value || '—'
}

const SCORE_LABELS: Record<string, string> = {
  total: '综合', technical: '技术', sector: '板块', fundamental: '基本面',
  macro: '宏观', probability: '模型概率', execution: '执行', final_rank: '最终排名',
  potential: '潜力', money_strength: '资金强度', future_up: '未来上涨',
}

function scoreLabel(key: string): string {
  return SCORE_LABELS[key] || key
}

function scoreEntries(task: PaperPositionTask): Array<[string, number]> {
  return Object.entries(task.decision?.scores || {})
    .filter((entry): entry is [string, number] => typeof entry[1] === 'number')
}

function openDecision(task: PaperPositionTask): void {
  decisionTask.value = task
  decisionOpen.value = true
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const [accountRows, taskRows] = await Promise.all([
      listPaperAccounts(), listPaperPositions(),
    ])
    accounts.value = accountRows
    tasks.value = taskRows
    detail.value = await getDeskAccount(ACCOUNT, 'backtest')
    lastUpdated.value = new Date().toISOString()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

async function monitor(): Promise<void> {
  busy.value = true
  try {
    const result = await monitorPaperPositions()
    ElMessage.success(`监控完成：成交 ${result.filled ?? 0}，退出 ${result.closed ?? 0}。`)
    await load()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = false
  }
}

async function refreshBars(): Promise<void> {
  busy.value = true
  try {
    const result = await refreshHeldBars()
    const submitted = (result.submitted as unknown[] | undefined)?.length ?? 0
    // 提交不等于完成：采集任务可能因源不支持在预检阶段失败，必须提示去任务页核对
    ElMessage.success(`已提交 ${submitted} 个周期的持仓 K 线刷新；执行结果请以「采集任务」页为准。`)
    await load()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = false
  }
}

async function cancelTask(task: PaperPositionTask): Promise<void> {
  try {
    await cancelPaperPosition(task.task_id)
    ElMessage.success('任务已取消。')
    await load()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  }
}

function openAccounts(): void {
  void router.push({ path: '/accounts', query: { model: 'backtest', account: ACCOUNT } })
}

onMounted(() => {
  void load()
  timer = window.setInterval(() => {
    if (!busy.value && !loading.value) void load()
  }, 30000)
})
onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>

<template>
  <div class="page">
    <div class="spread strategy-head">
      <div>
        <span class="eyebrow">FUNNEL PAPER POSITIONS</span>
        <h1>回测持仓</h1>
        <p class="muted">funnel_paper 研究记账；计划价限价入场、止盈限价、止损触发市价，不接真实交易。</p>
      </div>
      <div class="row">
        <span class="muted updated-hint">更新于 {{ lastUpdated ? formatDateTime(lastUpdated) : '—' }}</span>
        <el-button size="small" @click="openAccounts">查看账户</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
        <el-button size="small" :loading="busy" @click="monitor">立即监控</el-button>
        <el-button size="small" type="primary" :loading="busy" @click="refreshBars">刷新持仓K线</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />

    <div class="grid grid-4">
      <StatCard label="账户权益" :value="formatNumber(account?.balance, 2)" hint="funnel_paper" tone="primary" />
      <StatCard label="可用资金" :value="formatNumber(account?.available, 2)" hint="回测账户可用" tone="info" />
      <StatCard label="持仓" :value="String(account?.positions ?? positions.length)" hint="账户持仓数" />
      <StatCard label="任务" :value="`${pending} 待成交 / ${openTasks} 持仓`" hint="全部任务" tone="warning" />
    </div>

    <PanelCard title="持仓任务" :subtitle="`${filtered.length} 条`" :loading="loading" flush>
      <template #extra>
        <el-radio-group v-model="status" size="small">
          <el-radio-button v-for="option in ['all', 'pending_entry', 'open', 'closed']" :key="option"
                           :value="option">{{ STATUS_LABELS[option] }}</el-radio-button>
        </el-radio-group>
      </template>
      <div v-if="filtered.length" class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr><th>状态</th><th>证券</th><th>信号</th><th>数量</th><th>入场限价</th><th>止损</th><th>止盈</th><th>K线</th><th>成交</th><th>退出</th><th>已实现</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="task in filtered" :key="task.task_id">
              <td><StatusTag :status="statusTag(task.status)" :label="statusLabel(task.status)" /></td>
              <td><SecurityTag :security-id="task.security_id" :name="task.name ?? null" /></td>
              <td>{{ signalLabel(task.signal) }}</td>
              <td class="mono">{{ task.quantity }}</td>
              <td class="mono">{{ task.entry_limit ?? '—' }}</td>
              <td class="mono">{{ task.stop_price ?? '—' }}</td>
              <td class="mono">{{ task.target_price ?? '—' }}</td>
              <td class="mono">{{ task.last_bar_at || '—' }}</td>
              <td class="mono">{{ task.entry_date || '—' }} @ {{ task.entry_price ?? '—' }}</td>
              <td class="mono">{{ task.exit_date || '—' }} @ {{ task.exit_price ?? '—' }}</td>
              <td class="mono">{{ task.realized_pnl ?? '—' }}</td>
              <td>
                <el-button size="small" text type="primary" @click="openDecision(task)">依据</el-button>
                <el-button v-if="task.status === 'pending_entry'" size="small" text type="danger"
                           @click="cancelTask(task)">取消</el-button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="muted empty-block">当前筛选下没有任务。</div>
    </PanelCard>

    <PanelCard title="账户持仓" :subtitle="`${positions.length} 只`" :loading="loading" flush>
      <div v-if="positions.length" class="scroll-x">
        <table class="quant-table">
          <thead><tr><th>证券</th><th>数量</th><th>成本</th><th>最新价</th><th>市值</th><th>浮动盈亏</th></tr></thead>
          <tbody>
            <tr v-for="row in positions" :key="String(row.security_id || row.instrument_id)">
              <td>
                <SecurityTag :security-id="String(row.security_id || row.instrument_id || '')"
                             :name="String(row.name ?? '') || null" />
              </td>
              <td class="mono">{{ row.quantity }}</td>
              <td class="mono">{{ row.average_price ?? '—' }}</td>
              <td class="mono">{{ row.last_price ?? '—' }}</td>
              <td class="mono">{{ formatNumber(row.market_value, 2) }}</td>
              <td class="mono">{{ formatNumber(row.float_profit, 2) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="muted empty-block">暂无账户持仓；待成交任务不会计入持仓。</div>
    </PanelCard>

    <el-drawer v-model="decisionOpen" direction="rtl" size="560px">
      <template #header>
        <div>
          <span class="eyebrow">买入依据 · research decision</span>
          <h2 class="decision-title">
            <SecurityTag :security-id="String(decisionTask?.security_id || '')"
                         :name="decisionTask?.name ?? null" />
          </h2>
        </div>
      </template>
      <div v-if="decisionTask" class="decision-body">
        <div v-if="!decisionTask.decision" class="muted empty-block">
          该任务没有保存买入依据（旧记录或候选已删除）。
        </div>
        <template v-else>
          <div class="decision-tags">
            <StatusTag :status="statusTag(decisionTask.status)" :label="statusLabel(decisionTask.status)" />
            <el-tag size="small" type="info" effect="plain">{{ signalLabel(decisionTask.signal) }}</el-tag>
            <el-tag size="small" :type="decisionTask.decision.production_eligible ? 'success' : 'info'">
              {{ decisionTask.decision.production_eligible ? '生产准入' : '研究观察，未准入' }}
            </el-tag>
          </div>

          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="来源运行">
              <span class="mono">{{ decisionTask.run_id }}</span>
            </el-descriptions-item>
            <el-descriptions-item label="扫描日">{{ decisionTask.decision.as_of_date || '—' }}</el-descriptions-item>
            <el-descriptions-item label="信号时间">
              {{ formatDateTime(decisionTask.decision.signal_created_at) }}
            </el-descriptions-item>
            <el-descriptions-item label="模型">{{ decisionTask.decision.model_version || '—' }}</el-descriptions-item>
            <el-descriptions-item label="参数版本">{{ decisionTask.decision.parameter_version || '—' }}</el-descriptions-item>
            <el-descriptions-item label="校准">{{ decisionTask.decision.calibration_version || '—' }}</el-descriptions-item>
            <el-descriptions-item label="层级 / 容量">
              {{ decisionTask.decision.layers_passed ?? '—' }} /
              {{ decisionTask.decision.capacity_pass ? '通过' : '未通过' }}
            </el-descriptions-item>
            <el-descriptions-item label="板块 / 行业">
              {{ decisionTask.decision.sector || '—' }} / {{ decisionTask.decision.industry || '—' }}
            </el-descriptions-item>
          </el-descriptions>

          <div class="decision-section">
            <h4>买入理由</h4>
            <ul v-if="decisionTask.decision.reasons?.length">
              <li v-for="reason in decisionTask.decision.reasons" :key="reason">{{ reason }}</li>
            </ul>
            <p v-else class="muted">候选记录没有理由文本。</p>
          </div>

          <div class="decision-section">
            <h4>评分</h4>
            <div class="score-grid">
              <div v-for="[key, value] in scoreEntries(decisionTask)" :key="key" class="score-item">
                <span class="eyebrow">{{ scoreLabel(key) }}</span>
                <strong class="mono">
                  {{ key === 'probability' ? `${formatNumber(value, 2)}%` : formatNumber(value, 2) }}
                </strong>
              </div>
            </div>
          </div>

          <div class="decision-section">
            <h4>计划与口径</h4>
            <el-descriptions :column="2" border size="small" label-width="80px">
              <el-descriptions-item label="入场限价">{{ decisionTask.entry_limit ?? '—' }}</el-descriptions-item>
              <el-descriptions-item label="止损">{{ decisionTask.stop_price ?? '—' }}</el-descriptions-item>
              <el-descriptions-item label="止盈">{{ decisionTask.target_price ?? '—' }}</el-descriptions-item>
              <el-descriptions-item label="复权锚点">
                {{ decisionTask.decision.adjustment_anchor || '—' }}
              </el-descriptions-item>
            </el-descriptions>
          </div>

          <p class="muted decision-note">
            纸面研究记账；概率和评分不是交易指令，生产准入以 production_eligible 为准。
          </p>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.strategy-head h1 { margin: 6px 0; font-size: 24px; }
.strategy-head p { margin: 0; font-size: 12px; }
.empty-block { padding: 24px 0; text-align: center; font-size: 12px; }
.updated-hint { font-size: 11px; margin-right: auto; align-self: center; }
.decision-title { margin: 4px 0 0; font-size: 15px; }
.decision-body { padding: 16px; }
.decision-tags { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
.decision-section { margin-top: 16px; }
.decision-section h4 { margin: 0 0 8px; font-size: 13px; color: var(--text-secondary); }
.decision-section ul { margin: 0; padding-left: 18px; font-size: 12px; line-height: 1.7; }
.score-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.score-item {
  display: flex; flex-direction: column; gap: 2px;
  padding: 6px 8px; border: 1px solid var(--border-color);
  border-radius: var(--radius-sm); background: var(--bg-surface);
}
.score-item strong { font-size: 13px; }
.decision-note { margin: 16px 0 0; font-size: 11px; }
</style>
