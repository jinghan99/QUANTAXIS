<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import StateBlock from '../../shared/components/StateBlock.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import SecurityTag from '../../shared/components/SecurityTag.vue'
import { getCollectionItems, getCollectionTask, repairCollectionTask,
  type CollectionTask, type TaskItem } from '../../api/collection'
import { errorMessage } from '../../shared/api/client'
import { formatDateTime, formatDuration, formatNumber } from '../../shared/utils/format'
import { progressRatio } from '../../shared/utils/metrics'
import { collectionPhaseLabel, collectionTaskName, isActiveStatus } from '../../shared/utils/collection'

const props = defineProps<{ modelValue: boolean; taskId: string }>()
const emit = defineEmits<{ 'update:modelValue': [boolean]; repaired: [] }>()

const task = ref<CollectionTask | null>(null)
const items = ref<TaskItem[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
const page = ref(1)
const pageSize = 100
const itemError = ref<string | null>(null)
const itemsLoading = ref(false)
const repairing = ref(false)

const progress = computed(() => progressRatio(task.value?.processed ?? 0, task.value?.total ?? 0))
const taskName = computed(() => task.value ? collectionTaskName(task.value) : '采集任务')
const window = computed(() => {
  const params = task.value?.parameters
  if (!params) return '—'
  return `${params.start_date} → ${params.end_date}`
})
const securitiesCount = computed(() => task.value?.parameters.securities?.length ?? null)
const periodLabel = computed(() => {
  const labels: Record<string, string> = {
    day: '日线', week: '周线', '60min': '60 分钟（小时）', '30min': '30 分钟',
    '15min': '15 分钟', '5min': '5 分钟', '1min': '1 分钟',
  }
  const period = task.value?.parameters.period ?? 'day'
  return labels[period] ?? period
})
const pages = computed(() => Math.max(1, Math.ceil((task.value?.total ?? 0) / pageSize)))

async function loadItems(): Promise<void> {
  if (!props.taskId) return
  itemsLoading.value = true
  itemError.value = null
  try {
    const payload = await getCollectionItems(props.taskId, (page.value - 1) * pageSize, pageSize)
    items.value = payload.items
  } catch (cause) {
    itemError.value = errorMessage(cause)
  } finally {
    itemsLoading.value = false
  }
}

async function repair(): Promise<void> {
  if (!task.value) return
  repairing.value = true
  try {
    const repaired = await repairCollectionTask(task.value.task_id)
    ElMessage.success(`已按失败证券创建修复任务：${collectionTaskName(repaired)}`)
    emit('repaired')
    await load()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    repairing.value = false
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  task.value = null
  items.value = []
  page.value = 1
  try {
    task.value = await getCollectionTask(props.taskId)
    await loadItems()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

watch(() => [props.modelValue, props.taskId], ([open]) => {
  if (open && props.taskId) void load()
})

function changePage(value: number): void {
  page.value = value
  void loadItems()
}
</script>

<template>
  <el-drawer
    :model-value="modelValue" direction="rtl" size="820px"
    @update:model-value="value => emit('update:modelValue', value)"
  >
    <template #header>
      <div class="task-header">
        <div>
          <span class="eyebrow">采集任务回执</span>
          <h2 class="task-title">{{ taskName }}</h2>
        </div>
        <div class="row">
          <StatusTag v-if="task" :status="task.status" />
          <el-button v-if="task && task.failed > 0 && ['partial', 'failed'].includes(task.status)"
                     size="small" type="warning" :loading="repairing" @click="repair">
            自动修复失败 ({{ task.failed }})
          </el-button>
        </div>
      </div>
    </template>

    <div class="task-body">
      <StateBlock :state="loading ? 'loading' : error ? 'error' : task ? 'ready' : 'empty'"
                  :message="error || '任务不存在'" @retry="load">
        <template v-if="task">
          <div class="task-summary">
            <div class="summary-item">
              <span class="eyebrow">状态</span>
              <StatusTag :status="task.status" />
            </div>
            <div class="summary-item">
              <span class="eyebrow">阶段</span>
              <span class="mono">{{ collectionPhaseLabel(task.phase) }}</span>
            </div>
            <div class="summary-item">
              <span class="eyebrow">周期</span>
              <span class="mono">{{ periodLabel }}</span>
            </div>
            <div class="summary-item">
              <span class="eyebrow">窗口</span>
              <span class="mono">{{ window }}</span>
            </div>
            <div class="summary-item">
              <span class="eyebrow">模式</span>
              <span class="mono">
                {{ task.parameters.mode === 'full' ? '全量覆盖' : '增量更新' }} /
                {{ task.parameters.source_mode === 'tdx_archive' ? 'TDX 日线包' : 'TDX 协议' }}
              </span>
            </div>
          </div>

          <div class="progress-block">
            <div class="spread">
              <span class="secondary">处理进度</span>
              <span class="mono">{{ formatNumber(task.processed, 0) }} / {{ formatNumber(task.total, 0) }}
                · 成功 {{ formatNumber(task.succeeded, 0) }} · 失败 {{ formatNumber(task.failed, 0) }}</span>
            </div>
            <el-progress :percentage="Math.round(progress * 100)"
                         :status="task.status === 'failed' ? 'exception' : task.status === 'completed' ? 'success' : undefined"
                         :stroke-width="8"
                         :striped="isActiveStatus(task.status)"
                         :striped-flow="task.status === 'running'" />
          </div>

          <el-descriptions :column="2" border size="small" class="task-descriptions">
            <el-descriptions-item label="证券数量">
              {{ task.parameters.scope === 'all' ? '全部已采集证券'
                : securitiesCount === null ? 'TDX 全市场请求'
                : formatNumber(securitiesCount, 0) }}
            </el-descriptions-item>
            <el-descriptions-item label="校验状态">
              <StatusTag v-if="task.validation_status" :status="task.validation_status" />
              <span v-else class="muted">—</span>
            </el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ formatDateTime(task.created_at) }}</el-descriptions-item>
            <el-descriptions-item label="结束时间">{{ formatDateTime(task.finished_at) }}</el-descriptions-item>
            <el-descriptions-item label="耗时">
              {{ formatDuration(task.created_at, task.finished_at) }}
            </el-descriptions-item>
            <el-descriptions-item label="当前证券">{{ task.current_security || '—' }}</el-descriptions-item>
          </el-descriptions>

          <el-alert v-if="task.error" type="error" :closable="false" show-icon
                    :title="task.error" class="task-alert" />
          <el-alert v-if="task.reasons?.length" type="warning" :closable="false" show-icon
                    :title="task.reasons.join('；')" class="task-alert" />

          <div class="panel">
            <div class="panel-head">
              <h3 class="panel-title">逐证券回执</h3>
              <span class="muted">第 {{ page }} / {{ pages }} 页</span>
            </div>
            <StateBlock :state="itemsLoading ? 'loading' : itemError ? 'error' : items.length ? 'ready' : 'empty'"
                        :message="itemError || '暂无逐证券记录'" compact @retry="loadItems">
              <el-table :data="items" size="small" max-height="340">
                <el-table-column label="证券" min-width="180">
                  <template #default="{ row }">
                    <SecurityTag :security-id="row.security_id" />
                  </template>
                </el-table-column>
                <el-table-column label="状态" min-width="90">
                  <template #default="{ row }">
                    <StatusTag v-if="row.status" :status="row.status" />
                    <span v-else class="muted">—</span>
                  </template>
                </el-table-column>
                <el-table-column label="阶段" min-width="100">
                  <template #default="{ row }">
                    <span class="mono">{{ collectionPhaseLabel(row.phase) }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="行数" align="right" min-width="80">
                  <template #default="{ row }">{{ formatNumber(row.rows, 0) }}</template>
                </el-table-column>
                <el-table-column label="校验" min-width="90">
                  <template #default="{ row }">
                    <StatusTag v-if="row.validation_status" :status="row.validation_status" />
                    <span v-else class="muted">—</span>
                  </template>
                </el-table-column>
                <el-table-column label="错误" min-width="160">
                  <template #default="{ row }">
                    <span class="down">{{ row.error || '—' }}</span>
                  </template>
                </el-table-column>
              </el-table>
            </StateBlock>
            <div class="pager">
              <el-pagination :current-page="page" :page-size="pageSize" :total="task.total"
                             layout="prev, pager, next" small @current-change="changePage" />
            </div>
          </div>
        </template>
      </StateBlock>
    </div>
  </el-drawer>
</template>

<style scoped>
.task-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}

.task-header h2 {
  margin: 4px 0 0;
  font-size: 15px;
  word-break: break-word;
}

.task-title {
  font-family: var(--font-sans);
  font-weight: 600;
  line-height: 1.4;
}

.task-body {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.task-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}

.summary-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  min-width: 0;
}

.summary-item .mono {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.progress-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px 14px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-panel);
}

.task-descriptions {
  margin-top: 2px;
}

.task-alert {
  margin-top: 2px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  padding: 10px 12px;
  border-top: 1px solid var(--border-color);
}

@media (max-width: 640px) {
  .task-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .task-body {
    padding: 12px;
  }
}
</style>
