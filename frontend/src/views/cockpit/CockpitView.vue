<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import StatCard from '../../shared/components/StatCard.vue'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import SignalMessageList from '../../shared/components/SignalMessageList.vue'
import TaskDrawer from '../../components/collection/TaskDrawer.vue'
import MarketPulse from '../../components/cockpit/MarketPulse.vue'
import { getMarketOverview, getOverview, type MarketBreadth } from '../../api/market'
import { getCollectionTasks, type CollectionTask } from '../../api/collection'
import { getReadiness, getSchedulerJobs } from '../../api/system'
import { listAccounts } from '../../api/accounts'
import {
  getSignalFeed, markSignalsRead, refreshSignals, type SignalMessage,
} from '../../api/signals'
import { errorMessage } from '../../shared/api/client'
import { useAsync } from '../../shared/composables/useAsync'
import { formatCompact, formatDate, formatDateTime, formatNumber } from '../../shared/utils/format'
import { progressRatio } from '../../shared/utils/metrics'
import { collectionTaskName, isActiveStatus } from '../../shared/utils/collection'

const router = useRouter()
const overview = useAsync(getOverview)
const market = useAsync<MarketBreadth>(signal => getMarketOverview({ limit: 1 }, signal))
const tasks = useAsync(signal => getCollectionTasks(8, signal))
const jobs = useAsync(getSchedulerJobs)
const readiness = useAsync(getReadiness)
const signals = useAsync(signal => getSignalFeed({ limit: 8 }, signal))
const accounts = useAsync(async () => {
  const [backtest, realtime] = await Promise.all([listAccounts('backtest'), listAccounts('realtime')])
  return { backtest: backtest.length, realtime: realtime.length, total: backtest.length + realtime.length }
})

const drawerOpen = ref(false)
const selectedTask = ref('')
const signalChecking = ref(false)

const counts = computed(() => overview.data.value?.counts ?? null)
const references = computed(() => overview.data.value?.reference_dates ?? null)
const marketData = computed(() => market.data.value)
const signalItems = computed(() => signals.data.value?.items ?? [])
const signalUnread = computed(() => signals.data.value?.unread ?? 0)
const signalSources = computed(() => signals.data.value?.latest_delivery?.sources ?? [])
const signalSubtitle = computed(() => {
  const latest = signals.data.value?.latest_delivery
  if (!latest) return '还没有投递记录 · 可在「信号管理」中立即检查'
  return `最近投递 ${formatDateTime(latest.started_at)} · 数据日 ${latest.as_of} · ` +
    `投递 ${formatNumber(latest.counts.delivered ?? 0, 0)} 条`
})

const marketSubtitle = computed(() => {
  const data = marketData.value
  if (!data) return 'A股全市场 · 涨跌家数与涨跌停分布'
  const coverage = formatNumber(data.coverage.ratio * 100, 1)
  return `A股全市场 · 截至 ${data.as_of} · 覆盖 ${coverage}%`
})
const marketRating = computed(() => {
  const rating = marketData.value?.rating
  if (!rating) return null
  const tone = rating.score >= 6 ? 'up' : rating.score >= 4 ? 'flat' : 'down'
  return { score: formatNumber(rating.score, 1), tone }
})
const marketEmpty = computed(() => !marketData.value?.universe.total)
const marketPartial = computed(() => marketData.value?.coverage.status === 'partial')
const recentTasks = computed(() => (tasks.data.value ?? []).slice(0, 8))
const jobRows = computed(() => jobs.data.value ?? [])
const accountStats = computed(() => accounts.data.value ?? { backtest: 0, realtime: 0, total: 0 })

function openTask(task: CollectionTask): void {
  selectedTask.value = task.task_id
  drawerOpen.value = true
}

function taskWindow(task: CollectionTask): string {
  return `${task.parameters.start_date} → ${task.parameters.end_date}`
}

const SOURCE_STATUS_LABELS: Record<string, string> = {
  available: '可用', partial: '部分', degraded: '降级', unavailable: '不可用',
  skipped: '跳过', disabled: '已关闭', failed: '失败',
}

function sourceStatusLabel(status: string): string {
  return SOURCE_STATUS_LABELS[status] ?? status
}

async function openSignal(message: SignalMessage): Promise<void> {
  if (!message.read_at) {
    try {
      await markSignalsRead({ message_ids: [message.message_id] })
    } catch (cause) {
      ElMessage.warning(`标记已读失败：${errorMessage(cause)}`)
    }
  }
  if (message.link) void router.push(message.link)
  else void router.push('/system/signals')
}

async function checkSignals(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '将按「信号管理」中的来源与范围重新收集，并把新消息写入共享 dev 库的 signal_messages 集合；不会下单或改变持仓。',
      '立即检查信号消息',
      { confirmButtonText: '开始检查', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  signalChecking.value = true
  try {
    const receipt = await refreshSignals({ trigger: 'manual' })
    await signals.run()
    ElMessage.success(
      `投递${receipt.status === 'completed' ? '完成' : receipt.status === 'partial' ? '部分完成' : '结束'}：` +
      `新收 ${receipt.counts.delivered ?? 0} 条，写入 ${receipt.counts.inserted ?? 0} 条 / 更新 ${receipt.counts.updated ?? 0} 条`,
    )
  } catch (cause) {
    ElMessage.error(`检查信号失败：${errorMessage(cause)}`)
  } finally {
    signalChecking.value = false
  }
}

let pollTimer: number | undefined

onMounted(() => {
  void overview.run()
  void market.run()
  void tasks.run()
  void jobs.run()
  void readiness.run()
  void signals.run()
  void accounts.run()
  // 只读轮询：每分钟刷新最近消息，不触发投递。
  pollTimer = window.setInterval(() => { void signals.run() }, 60_000)
})

onBeforeUnmount(() => {
  if (pollTimer) window.clearInterval(pollTimer)
})
</script>

<template>
  <div class="page">
    <section class="hero">
      <div class="hero-main">
        <span class="eyebrow">QUANTAXIS · LOCAL COCKPIT</span>
        <h1>市场数据驾驶舱</h1>
        <p>行情覆盖、采集流水、定时任务与账户入口集中在一个视图里；所有数字都来自当前后端接口。</p>
      </div>
      <div class="hero-side">
        <div class="hero-chip">
          <span class="dot" :class="readiness.data.value?.status === 'ready' ? 'live' : ''" />
          <span>{{ readiness.data.value?.status || '检测中' }}</span>
          <span class="muted">{{ readiness.data.value?.environment || '—' }}</span>
        </div>
        <div class="hero-chip mono">Mongo {{ readiness.data.value?.mongodb_database || '—' }}</div>
        <div class="hero-chip mono">更新 {{ formatDate(references?.SH?.date) }}</div>
      </div>
    </section>

    <div class="grid grid-4">
      <StatCard label="证券总数" icon="tasks" :loading="overview.loading.value"
                :value="formatNumber(counts?.stock_list, 0)" hint="stock_list 参考列表" />
      <StatCard label="日线记录" icon="chart" :loading="overview.loading.value"
                :value="formatCompact(counts?.stock_day)" hint="stock_day · 估算" tone="primary" />
      <StatCard label="前复权记录" icon="chart" :loading="overview.loading.value"
                :value="formatCompact(counts?.stock_day_qfq)" hint="stock_day_qfq · 估算" tone="info" />
      <StatCard label="采集任务" icon="tasks" :loading="overview.loading.value"
                :value="formatNumber(counts?.market_data_tasks, 0)" hint="market_data_tasks" tone="warning" />
    </div>

    <PanelCard title="信号消息" :subtitle="signalSubtitle"
               :loading="signals.loading.value" :error="signals.error.value"
               :empty="!signalItems.length"
               empty-text="最近没有信号消息；持仓或自选出现缠论、VPA、止损止盈信号后会投递到这里"
               @retry="signals.run">
      <template #extra>
        <span v-if="signalUnread" class="unread-badge">{{ formatNumber(signalUnread, 0) }} 条未读</span>
        <el-button size="small" :loading="signalChecking" @click="checkSignals">检查信号</el-button>
        <el-button size="small" text type="primary" @click="router.push('/system/signals')">
          信号管理 →
        </el-button>
      </template>
      <SignalMessageList :items="signalItems" @open="openSignal" />
      <div v-if="signalSources.length" class="source-strip">
        <span class="eyebrow">来源</span>
        <span v-for="source in signalSources" :key="source.source" class="source-chip"
              :class="`src-${source.status}`" :title="source.notes.join('\n') || '无补充说明'">
          {{ source.label }}
          <span class="mono">{{ source.as_of || '—' }}</span>
          <span class="mono">{{ formatNumber(source.messages, 0) }} 条</span>
          <span class="muted">{{ sourceStatusLabel(source.status) }}</span>
        </span>
        <span class="muted source-note">
          消息按信号自身日期标注；数据日落后或部分来源不可用时会在来源标签中显示。
        </span>
      </div>
    </PanelCard>

    <div class="grid grid-2-1">
      <PanelCard title="行情概览" :subtitle="marketSubtitle"
                 :loading="market.loading.value" :error="market.error.value"
                 :empty="marketEmpty" empty-text="最近交易日没有可用的全市场行情"
                 @retry="market.run">
        <template #extra>
          <span v-if="marketRating" class="badge" :class="marketRating.tone">
            {{ marketRating.score }} 分
          </span>
          <el-button size="small" text type="primary" @click="router.push('/market')">进入行情 →</el-button>
        </template>
        <el-alert v-if="marketPartial" type="error" :closable="false" show-icon
                  :title="`当前概览仅覆盖 ${formatNumber((marketData?.coverage.ratio ?? 0) * 100, 1)}% 股票清单，涨跌家数不完整`"
                  class="pulse-alert" />
        <MarketPulse :data="marketData" />
      </PanelCard>

      <PanelCard title="定时任务" subtitle="jobs_dev" :loading="jobs.loading.value"
                 :error="jobs.error.value" :empty="!jobRows.length" empty-text="没有注册定时任务"
                 @retry="jobs.run">
        <ul class="job-list">
          <li v-for="job in jobRows" :key="job.id" class="job-item">
            <div class="job-main">
              <span class="job-name">{{ job.name || job.id }}</span>
              <span class="mono muted">{{ job.id }}</span>
            </div>
            <div class="job-next">
              <span class="eyebrow">下次</span>
              <span class="mono">{{ formatDateTime(job.nextruntime) }}</span>
            </div>
          </li>
        </ul>
      </PanelCard>
    </div>

    <div class="grid grid-2-1">
      <PanelCard title="采集流水" subtitle="最近 8 个任务" :loading="tasks.loading.value"
                 :error="tasks.error.value" :empty="!recentTasks.length" empty-text="还没有采集任务"
                 flush @retry="tasks.run">
        <template #extra>
          <el-button size="small" text type="primary" @click="router.push('/collection?tab=collect')">全部任务 →</el-button>
        </template>
        <div class="scroll-x">
          <table class="quant-table">
            <thead>
              <tr><th>任务名称</th><th>状态</th><th>窗口</th><th>进度</th><th>成功 / 失败</th><th>创建时间</th></tr>
            </thead>
            <tbody>
              <tr v-for="task in recentTasks" :key="task.task_id"
                  :class="['clickable', { 'row-active': task.status === 'running' }]"
                  @click="openTask(task)">
                <td class="task-name">{{ collectionTaskName(task) }}</td>
                <td><StatusTag :status="task.status" /></td>
                <td class="mono">{{ taskWindow(task) }}</td>
                <td>
                  <el-progress :percentage="Math.round(progressRatio(task.processed, task.total) * 100)"
                               :stroke-width="6" :show-text="false"
                               :striped="isActiveStatus(task.status)"
                               :striped-flow="task.status === 'running'"
                               :status="task.status === 'failed' ? 'exception'
                                 : task.status === 'completed' ? 'success' : undefined" />
                  <span class="mono progress-text">{{ task.processed }} / {{ task.total }}</span>
                </td>
                <td class="mono">
                  <span class="up">{{ formatNumber(task.succeeded, 0) }}</span> /
                  <span :class="task.failed ? 'down' : 'muted'">{{ formatNumber(task.failed, 0) }}</span>
                </td>
                <td class="mono muted">{{ formatDateTime(task.created_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </PanelCard>

      <PanelCard title="账户概览" subtitle="QIFI 接口" :loading="accounts.loading.value"
                 :error="accounts.error.value" @retry="accounts.run">
        <template #extra>
          <el-button size="small" text type="primary" @click="router.push('/accounts')">账户分析 →</el-button>
        </template>
        <div class="account-grid">
          <div class="account-stat">
            <span class="eyebrow">回测账户</span>
            <span class="metric metric-xl">{{ formatNumber(accountStats.backtest, 0) }}</span>
          </div>
          <div class="account-stat">
            <span class="eyebrow">实时账户</span>
            <span class="metric metric-xl">{{ formatNumber(accountStats.realtime, 0) }}</span>
          </div>
        </div>
        <el-empty v-if="!accountStats.total" description="当前没有 QIFI 账户；完成回测保存后自动出现" :image-size="54" />
        <p v-else class="muted account-note">账户明细在「账户分析」中查看，支持资金曲线、成交与持仓。</p>
        <div class="risk-note">
          <span class="dot" />
          <span>本页只读：不触发采集、回测或交易。</span>
        </div>
      </PanelCard>
    </div>

    <TaskDrawer v-model="drawerOpen" :task-id="selectedTask" />
  </div>
</template>

<style scoped>
.hero {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  padding: 22px 24px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-lg);
  background:
    radial-gradient(1000px 180px at 10% -40%, rgba(41, 121, 255, 0.22), transparent 70%),
    var(--bg-panel);
  box-shadow: var(--shadow-panel);
  flex-wrap: wrap;
}

.hero h1 {
  margin: 8px 0 6px;
  font-size: 26px;
  letter-spacing: 0.5px;
}

.hero p {
  margin: 0;
  color: var(--text-secondary);
  font-size: 12px;
  max-width: 640px;
}

.hero-side {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.hero-chip {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: rgba(11, 14, 20, 0.55);
  font-size: 11px;
  color: var(--text-secondary);
}

.pulse-alert {
  margin-bottom: 10px;
}

.unread-badge {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid rgba(255, 61, 113, 0.45);
  background: rgba(255, 61, 113, 0.12);
  color: #ff7a9c;
  font-size: 11px;
  font-family: var(--font-mono);
}

.source-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border-color);
}

.source-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-color);
  background: rgba(255, 255, 255, 0.02);
  font-size: 11px;
  color: var(--text-secondary);
}

.source-chip.src-available { border-color: rgba(0, 230, 118, 0.35); }
.source-chip.src-partial,
.source-chip.src-degraded { border-color: rgba(255, 160, 0, 0.45); }
.source-chip.src-unavailable,
.source-chip.src-failed { border-color: rgba(255, 61, 113, 0.45); }
.source-chip.src-skipped,
.source-chip.src-disabled { opacity: 0.7; }

.source-note {
  font-size: 10px;
}

.job-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.job-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
}

.job-item:hover {
  background: rgba(255, 255, 255, 0.03);
  border-color: var(--border-color);
}

.job-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.job-name {
  font-size: 12px;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.job-main .mono,
.job-next .mono {
  font-size: 11px;
}

.job-next {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  flex-shrink: 0;
}

.job-next .mono {
  color: var(--color-info);
}

.clickable {
  cursor: pointer;
}

.task-name {
  font-family: var(--font-sans);
  font-size: 12px;
  white-space: normal;
  min-width: 220px;
  line-height: 1.4;
}

.progress-text {
  font-size: 10px;
  color: var(--text-muted);
  display: block;
  margin-top: 2px;
}

.account-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.account-stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}

.account-note {
  font-size: 11px;
  margin: 12px 0 0;
}

.risk-note {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--border-color);
  font-size: 11px;
  color: var(--text-muted);
}

@media (max-width: 860px) {
  .hero {
    padding: 18px;
  }

  .hero h1 {
    font-size: 22px;
  }
}
</style>
