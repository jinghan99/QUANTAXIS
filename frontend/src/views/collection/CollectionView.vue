<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatCard from '../../shared/components/StatCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import TaskDrawer from '../../components/collection/TaskDrawer.vue'
import CollectionLauncher from '../../components/collection/CollectionLauncher.vue'
import {
  getCollectionOverview, getCollectionTasks, getFunnelJobRuns,
  type CollectionLevelOverview, type CollectionTask, type FunnelJobKind, type FunnelJobRun,
} from '../../api/collection'
import { useAsync } from '../../shared/composables/useAsync'
import { errorMessage } from '../../shared/api/client'
import { formatCompact, formatDateTime, formatDuration, formatNumber } from '../../shared/utils/format'
import { progressRatio } from '../../shared/utils/metrics'
import { collectionPhaseLabel, collectionTaskName, funnelJobName, isActiveStatus } from '../../shared/utils/collection'

const route = useRoute()
const activeTab = ref<'data' | 'collect'>(String(route.query.tab ?? '') === 'collect' ? 'collect' : 'data')
const tasks = useAsync(signal => getCollectionTasks(50, signal))
const overview = useAsync(signal => getCollectionOverview(signal))
const status = ref('all')
const activeKind = ref<'kline' | FunnelJobKind>('kline')
const jobRuns = ref<FunnelJobRun[]>([])
const jobsLoading = ref(false)
const jobsError = ref<string | null>(null)
const autoRefresh = ref(false)
const drawerOpen = ref(false)
const selected = ref('')
let timer: number | null = null

const rows = computed(() => tasks.data.value ?? [])
const filtered = computed(() => status.value === 'all' ? rows.value : rows.value.filter(task => task.status === status.value))
const running = computed(() => rows.value.filter(task => ['queued', 'running'].includes(task.status)).length)
const failed = computed(() => rows.value.filter(task => task.status === 'failed').length)
const completed = computed(() => rows.value.filter(task => task.status === 'completed').length)
const jobCompleted = computed(() => jobRuns.value.filter(item => item.status === 'completed').length)
const jobFailed = computed(() => jobRuns.value.filter(item => item.status === 'failed').length)
const jobLatest = computed(() => jobRuns.value[0]?.as_of_date || '—')
const overviewItems = computed<CollectionLevelOverview[]>(() => overview.data.value?.items ?? [])
const coveredLevels = computed(() => overviewItems.value.filter(item => item.status === 'available').length)
const totalDocuments = computed(() => overviewItems.value.reduce((sum, item) => sum + item.documents, 0))
const latestDataDate = computed(() => overviewItems.value
  .map(item => item.max_date)
  .filter((value): value is string => Boolean(value))
  .sort()
  .at(-1) ?? '—')
const activeLoading = computed(() => activeTab.value === 'data' ? overview.loading.value : tasks.loading.value)

async function loadJobs(kind = activeKind.value): Promise<void> {
  if (kind === 'kline') return
  jobsLoading.value = true
  jobsError.value = null
  try {
    jobRuns.value = await getFunnelJobRuns(kind)
  } catch (cause) {
    jobsError.value = errorMessage(cause)
  } finally {
    jobsLoading.value = false
  }
}

function changeKind(value: string): void {
  activeKind.value = value as 'kline' | FunnelJobKind
  if (activeKind.value === 'kline') void tasks.run()
  else void loadJobs()
}

function refreshAll(): void {
  if (activeTab.value === 'data') {
    void overview.run()
    return
  }
  if (activeKind.value === 'kline') void tasks.run()
  else void loadJobs()
}

function changeTab(value: string | number): void {
  activeTab.value = value === 'collect' ? 'collect' : 'data'
  void refreshAll()
}
const statusOptions = ['all', 'queued', 'running', 'completed', 'partial', 'failed', 'cancelled', 'unsupported', 'interrupted']

function openTask(task: CollectionTask): void {
  selected.value = task.task_id
  drawerOpen.value = true
}

function toggleAuto(value: boolean): void {
  autoRefresh.value = value
  if (timer) {
    window.clearInterval(timer)
    timer = null
  }
  if (value) timer = window.setInterval(refreshAll, 15000)
}

onMounted(() => {
  const requested = String(route.query.task ?? '')
  if (requested) {
    activeTab.value = 'collect'
    selected.value = requested
    drawerOpen.value = true
  }
  void tasks.run()
  void overview.run()
})
onBeforeUnmount(() => { if (timer) window.clearInterval(timer) })
</script>

<template>
  <div class="page">
    <div class="spread collection-head">
      <div>
        <span class="eyebrow">PERIODIC COLLECTION PIPELINE</span>
        <h1>采集任务</h1>
        <p class="muted">任务、逐证券回执与校验状态都来自后端；HTTP 202 只代表排队，结果以回执为准。</p>
      </div>
      <div class="row">
        <el-switch :model-value="autoRefresh" inline-prompt active-text="自动" inactive-text="手动"
                   @update:model-value="toggleAuto(Boolean($event))" />
        <el-select v-model="status" size="small" style="width: 130px">
          <el-option v-for="item in statusOptions" :key="item" :label="item === 'all' ? '全部状态' : item" :value="item" />
        </el-select>
        <el-button size="small" type="primary" :loading="activeLoading" @click="refreshAll">刷新</el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="collection-tabs" @tab-change="changeTab">
      <el-tab-pane label="数据管理" name="data">
        <div class="grid grid-4">
          <StatCard label="数据级别" :value="formatNumber(overviewItems.length, 0)"
                    :loading="overview.loading.value" tone="primary" hint="日/分钟/周/月/年" />
          <StatCard label="已覆盖" :value="formatNumber(coveredLevels, 0)"
                    :loading="overview.loading.value" tone="info" hint="至少一条记录" />
          <StatCard label="总记录（估算）" :value="formatCompact(totalDocuments)"
                    :loading="overview.loading.value" tone="down" hint="MongoDB documents" />
          <StatCard label="最近数据日" :value="latestDataDate"
                    :loading="overview.loading.value" tone="info" hint="各级别最大日期" />
        </div>

        <PanelCard title="行情数据保存情况" subtitle="GET /data/collection/overview"
                   :loading="overview.loading.value" :error="overview.error.value"
                   :empty="!overviewItems.length" empty-text="暂无行情数据概览"
                   @retry="overview.run" flush>
          <div class="scroll-x">
            <table class="quant-table">
              <thead>
                <tr><th>级别</th><th>集合</th><th>状态</th><th>记录数（估算）</th>
                  <th>证券数</th><th>日期范围</th><th>市场分布</th></tr>
              </thead>
              <tbody>
                <tr v-for="item in overviewItems" :key="item.collection">
                  <td>{{ item.label }}</td>
                  <td class="mono muted">{{ item.collection }}</td>
                  <td><StatusTag :status="item.status" /></td>
                  <td class="mono">{{ formatCompact(item.documents) }}</td>
                  <td class="mono">{{ item.securities ? formatNumber(item.securities, 0) : '—' }}</td>
                  <td class="mono">{{ item.min_date || '—' }} → {{ item.max_date || '—' }}</td>
                  <td class="mono muted">
                    <span v-for="(count, market) in item.markets" :key="market" class="market-count">
                      {{ market }} {{ formatNumber(count, 0) }}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-if="overview.data.value?.notes" class="data-notes">
            <span v-for="note in overview.data.value.notes" :key="note" class="muted">· {{ note }}</span>
          </div>
        </PanelCard>
      </el-tab-pane>

      <el-tab-pane label="采集管理" name="collect">
    <PanelCard title="发起采集" subtitle="K 线（日/周/小时/分钟） / 板块 / 基准 / 财务">
      <CollectionLauncher @submitted="refreshAll" @kind="changeKind" />
    </PanelCard>

    <div v-if="activeKind === 'kline'" class="grid grid-4">
      <StatCard label="任务总数" :value="formatNumber(rows.length, 0)" :loading="tasks.loading.value" tone="primary" />
      <StatCard label="运行中" :value="formatNumber(running, 0)" :loading="tasks.loading.value" tone="info"
                hint="排队 + 运行" />
      <StatCard label="已完成" :value="formatNumber(completed, 0)" :loading="tasks.loading.value" tone="down" />
      <StatCard label="失败" :value="formatNumber(failed, 0)" :loading="tasks.loading.value" tone="up" />
    </div>
    <div v-else class="grid grid-4">
      <StatCard label="运行记录" :value="formatNumber(jobRuns.length, 0)" :loading="jobsLoading" tone="primary" />
      <StatCard label="最近日期" :value="jobLatest" :loading="jobsLoading" hint="as_of_date" tone="info" />
      <StatCard label="已完成" :value="formatNumber(jobCompleted, 0)" :loading="jobsLoading" tone="down" />
      <StatCard label="失败" :value="formatNumber(jobFailed, 0)" :loading="jobsLoading" tone="up" />
    </div>

    <PanelCard v-if="activeKind === 'kline'" title="K 线任务流水" :subtitle="`${filtered.length} 条`"
               :loading="tasks.loading.value" :error="tasks.error.value" :empty="!filtered.length"
               empty-text="没有符合条件的任务" flush @retry="tasks.run">
      <div class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr>
              <th>任务名称</th><th>状态</th><th>阶段</th><th>窗口</th><th>证券</th>
              <th>进度</th><th>成功 / 失败</th><th>耗时</th><th>创建时间</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="task in filtered" :key="task.task_id"
                :class="['clickable', { 'row-active': task.status === 'running' }]"
                @click="openTask(task)">
              <td class="task-name">{{ collectionTaskName(task) }}</td>
              <td><StatusTag :status="task.status" /></td>
              <td class="muted">{{ collectionPhaseLabel(task.phase) }}</td>
              <td class="mono">{{ task.parameters.start_date }} → {{ task.parameters.end_date }}</td>
              <td class="mono">
                {{ task.parameters.scope === 'all'
                  ? '全部已采集'
                  : task.parameters.securities?.length ?? 'TDX 全市场' }}
              </td>
              <td class="progress-cell">
                <el-progress :percentage="Math.round(progressRatio(task.processed, task.total) * 100)"
                             :stroke-width="6" :show-text="false"
                             :striped="isActiveStatus(task.status)"
                             :striped-flow="task.status === 'running'"
                             :status="task.status === 'failed' ? 'exception'
                               : task.status === 'completed' ? 'success' : undefined" />
                <span class="mono progress-text">{{ task.processed }} / {{ task.total }}</span>
              </td>
              <td class="mono">
                <span class="up">{{ task.succeeded }}</span> /
                <span :class="task.failed ? 'down' : 'muted'">{{ task.failed }}</span>
              </td>
              <td class="mono muted">{{ formatDuration(task.created_at, task.finished_at) }}</td>
              <td class="mono muted">{{ formatDateTime(task.created_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>

    <PanelCard v-else :title="`${activeKind === 'board' ? '板块' : activeKind === 'benchmark' ? '基准' : '财务'}运行流水`"
               :subtitle="`${jobRuns.length} 条`" :loading="jobsLoading" :error="jobsError"
               :empty="!jobRuns.length" empty-text="暂无运行记录" flush @retry="loadJobs">
      <div class="scroll-x">
        <table class="quant-table">
          <thead><tr><th>任务名称</th><th>状态</th><th>日期</th><th>来源</th><th>数量</th><th>创建时间</th><th>错误</th></tr></thead>
          <tbody>
            <tr v-for="item in jobRuns" :key="item.task_id">
              <td class="task-name">{{ funnelJobName(item) }}</td>
              <td><StatusTag :status="item.status" /></td>
              <td class="mono">{{ item.as_of_date || '—' }}</td>
              <td class="mono muted">{{ item.source || '—' }}</td>
              <td class="mono">{{ formatNumber(item.count, 0) }} {{ item.count_label }}</td>
              <td class="mono muted">{{ formatDateTime(item.created_at) }}</td>
              <td class="down">{{ item.error || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>

      </el-tab-pane>
    </el-tabs>

    <TaskDrawer v-model="drawerOpen" :task-id="selected" @repaired="tasks.run" />
  </div>
</template>

<style scoped>
.collection-head h1 {
  margin: 6px 0 6px;
  font-size: 24px;
}

.collection-head p {
  margin: 0;
  font-size: 12px;
}

.clickable {
  cursor: pointer;
}

.task-name {
  font-family: var(--font-sans);
  font-size: 12px;
  white-space: normal;
  min-width: 200px;
  line-height: 1.4;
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

.collection-tabs {
  margin-top: 4px;
}

.collection-tabs :deep(.el-tabs__header) {
  margin-bottom: 14px;
}

.data-notes {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 10px;
  font-size: 11px;
  line-height: 1.5;
}

.market-count {
  margin-right: 10px;
  white-space: nowrap;
}

@media (max-width: 640px) {
  .collection-head h1 {
    font-size: 20px;
  }
}
</style>
