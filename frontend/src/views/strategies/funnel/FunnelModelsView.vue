<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import {
  activateModel, getDefaults, getTrainingWindow, listModels, listTrainingRuns, reloadModel, startTraining,
  type FunnelModel, type FunnelTrainingRun, type TrainingWindow,
} from '../../../api/strategies/funnel'
import { errorMessage } from '../../../shared/api/client'
import { formatDateTime, formatNumber } from '../../../shared/utils/format'

const router = useRouter()
const models = ref<FunnelModel[]>([])
const active = ref<FunnelModel | null>(null)
const runtime = ref<Record<string, unknown> | null>(null)
const training = ref<FunnelTrainingRun[]>([])
const activeTraining = ref<FunnelTrainingRun | null>(null)
const loading = ref(false)
const busy = ref('')
const error = ref<string | null>(null)
const trainingError = ref<string | null>(null)
const trainingMessage = ref('')
const windowInfo = ref<TrainingWindow | null>(null)
const form = ref({
  as_of: '', train_days: 180, valid_days: 30, test_days: 30,
  gap_days: 10, horizon: 10, limit: 0, n_estimators: 300, n_jobs: 4, activate: true,
})
let timer: number | null = null

const activeMetrics = computed(() => active.value?.metrics ?? {})
const trainingRunning = computed(() => Boolean(activeTraining.value))

async function loadModels(): Promise<void> {
  const payload = await listModels()
  models.value = payload.items ?? []
  active.value = payload.active ?? null
  runtime.value = payload.runtime ?? null
}

async function loadTraining(): Promise<void> {
  const payload = await listTrainingRuns()
  training.value = payload.items ?? []
  activeTraining.value = payload.active ?? null
  if (activeTraining.value) {
    const item = activeTraining.value
    trainingMessage.value = `${item.training_run_id} · ${item.status} · ${item.phase || '—'}`
    if (timer) window.clearTimeout(timer)
    timer = window.setTimeout(() => { void loadTraining().catch(() => undefined) }, 2500)
  }
}

async function loadWindow(apply = true): Promise<void> {
  if (!form.value.as_of) return
  try {
    const info = await getTrainingWindow(form.value.as_of, form.value.horizon)
    windowInfo.value = info
    if (apply) {
      form.value.train_days = info.recommended.train_days
      form.value.valid_days = info.recommended.valid_days
      form.value.test_days = info.recommended.test_days
      form.value.gap_days = info.recommended.gap_days
      form.value.horizon = info.recommended.horizon
    }
  } catch (cause) {
    trainingError.value = errorMessage(cause)
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const defaults = await getDefaults()
    if (!form.value.as_of) form.value.as_of = defaults.as_of_date || ''
    await Promise.all([loadModels(), loadTraining(), loadWindow()])
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

async function activate(version: string): Promise<void> {
  busy.value = version
  try {
    await activateModel(version)
    ElMessage.success(`已激活 ${version}`)
    await loadModels()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = ''
  }
}

async function reload(): Promise<void> {
  busy.value = 'reload'
  try {
    const payload = await reloadModel()
    ElMessage.success(`已重新加载 ${String((payload.runtime as Record<string, unknown> | undefined)?.model_version ?? '')}`)
    await loadModels()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = ''
  }
}

async function train(): Promise<void> {
  if (!form.value.as_of) { ElMessage.warning('请填写训练截止日'); return }
  busy.value = 'train'
  trainingError.value = null
  try {
    const payload = await startTraining({
      as_of: form.value.as_of, limit: Number(form.value.limit) || 0,
      n_estimators: Number(form.value.n_estimators) || 300,
      n_jobs: Number(form.value.n_jobs) || 4, activate: form.value.activate,
      train_days: Number(form.value.train_days) || 180,
      valid_days: Number(form.value.valid_days) || 30,
      test_days: Number(form.value.test_days) || 30,
      gap_days: Number(form.value.gap_days) || 10,
      horizon: Number(form.value.horizon) || 10,
    })
    ElMessage.success(`训练已提交：${payload.training_run_id}`)
    await loadTraining()
    if (!timer) timer = window.setTimeout(() => { void loadTraining() }, 1000)
  } catch (cause) {
    trainingError.value = errorMessage(cause)
    ElMessage.error(trainingError.value)
  } finally {
    busy.value = ''
  }
}

function windowRange(window: Record<string, unknown> | null | undefined, prefix: string): string {
  const start = window?.[`${prefix}_start`]
  const end = window?.[`${prefix}_end`]
  return start && end ? `${String(start)} ~ ${String(end)}` : '—'
}

function windowValue(window: Record<string, unknown> | null | undefined, key: string): string {
  const value = window?.[key]
  return value === undefined || value === null || value === '' ? '—' : String(value)
}

function trainingWindow(item: FunnelTrainingRun): Record<string, unknown> | null {
  const metrics = item.metrics as Record<string, unknown> | undefined
  const window = metrics?.window
  return window && typeof window === 'object' ? window as Record<string, unknown> : null
}

function modelStatus(item: FunnelModel): string {
  if (active.value?.model_version === item.model_version) return 'ready'
  return item.status === 'ready' ? 'completed' : item.status || 'unavailable'
}

onMounted(load)
onBeforeUnmount(() => { if (timer) window.clearTimeout(timer) })
</script>

<template>
  <div class="page">
    <div class="spread">
      <div>
        <span class="eyebrow">FUNNEL MODEL REGISTRY</span>
        <h1>XGB 模型训练与版本</h1>
        <p class="muted">Mongo 原生训练、时间切分、artifact 校验、版本激活。训练完成不等于生产准入。</p>
      </div>
      <div class="row">
        <el-button size="small" @click="router.push('/strategies/funnel')">返回漏斗</el-button>
        <el-button size="small" :loading="busy === 'reload'" @click="reload">重新加载当前模型</el-button>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />

    <div class="grid grid-4">
      <StatCard label="当前模型" :value="active?.model_version || '—'" :hint="`xgboost ${runtime?.runtime_version || '—'}`" tone="primary" />
      <StatCard label="测试 AUC" :value="formatNumber(activeMetrics.test_auc, 4)" hint="时间切分 OOS" tone="info" />
      <StatCard label="测试 RankIC" :value="formatNumber(activeMetrics.test_rank_ic, 4)" hint="逐日横截面" />
      <StatCard label="训练截止" :value="active?.training_end_date_upper_bound || '—'" :hint="`可用 ${active?.availability_date || '—'}`" />
    </div>

    <PanelCard v-if="active" title="当前模型训练数据范围" subtitle="时间切分；验证/测试与训练之间按 gap 天隔离标签">
      <div class="window-grid">
        <div><span class="eyebrow">训练</span><strong class="mono">{{ windowRange(active.training_data_window, 'train') }}</strong></div>
        <div><span class="eyebrow">验证</span><strong class="mono">{{ windowRange(active.training_data_window, 'valid') }}</strong></div>
        <div><span class="eyebrow">测试</span><strong class="mono">{{ windowRange(active.training_data_window, 'test') }}</strong></div>
        <div><span class="eyebrow">间隔 / 标签</span><strong class="mono">{{ windowValue(active.training_data_window, 'gap_days') }} / {{ windowValue(active.training_data_window, 'horizon') }}</strong></div>
      </div>
    </PanelCard>

    <PanelCard title="训练新模型" subtitle="按交易日切分，训练/验证/测试之间隔离标签">
      <div class="train-form">
        <label class="field"><span class="eyebrow">扫描截止日</span>
          <el-date-picker v-model="form.as_of" type="date" value-format="YYYY-MM-DD" size="small" style="width: 150px" @change="loadWindow(true)" />
        </label>
        <label class="field"><span class="eyebrow">训练天数</span>
          <el-input-number v-model="form.train_days" :min="60" :max="500" size="small" controls-position="right" />
        </label>
        <label class="field"><span class="eyebrow">验证天数</span>
          <el-input-number v-model="form.valid_days" :min="10" :max="120" size="small" controls-position="right" />
        </label>
        <label class="field"><span class="eyebrow">测试天数</span>
          <el-input-number v-model="form.test_days" :min="10" :max="120" size="small" controls-position="right" />
        </label>
        <label class="field"><span class="eyebrow">间隔天数</span>
          <el-input-number v-model="form.gap_days" :min="0" :max="60" size="small" controls-position="right" />
        </label>
        <label class="field"><span class="eyebrow">标签天数</span>
          <el-input-number v-model="form.horizon" :min="1" :max="60" size="small" controls-position="right" />
        </label>
        <el-button size="small" @click="loadWindow(true)">推荐周期</el-button>
        <label class="field"><span class="eyebrow">证券上限（0=全部）</span>
          <el-input-number v-model="form.limit" :min="0" :max="6000" size="small" controls-position="right" />
        </label>
        <label class="field"><span class="eyebrow">树数量</span>
          <el-input-number v-model="form.n_estimators" :min="10" :max="1000" size="small" controls-position="right" />
        </label>
        <label class="field"><span class="eyebrow">线程</span>
          <el-input-number v-model="form.n_jobs" :min="1" :max="32" size="small" controls-position="right" />
        </label>
        <el-checkbox v-model="form.activate">训练成功后自动激活</el-checkbox>
        <el-button size="small" type="primary" :loading="busy === 'train'" :disabled="trainingRunning" @click="train">
          {{ trainingRunning ? '训练进行中' : '开始训练' }}
        </el-button>
      </div>
      <p class="muted note">训练只读取隔离的 <code>funnel_bars</code> QFQ 日线；不连接 PostgreSQL。训练截止日必须晚于训练窗口，扫描日才能通过 PIT 校验。</p>
      <p class="muted note" v-if="windowInfo">
        可用交易日 {{ windowInfo.available_dates }}（{{ windowInfo.first_date }} ~ {{ windowInfo.last_date }}），
        推荐 训练/验证/测试 = {{ windowInfo.recommended.train_days }}/{{ windowInfo.recommended.valid_days }}/{{ windowInfo.recommended.test_days }}，
        最大训练 {{ windowInfo.max_train_days }} 天。{{ windowInfo.reason }}
      </p>
      <el-alert v-if="windowInfo && !windowInfo.feasible" type="warning" :closable="false" show-icon
                title="可用交易日不足最小训练窗口，请缩短验证/测试天数或更换截止日" />
      <el-alert v-if="trainingError" type="error" :closable="false" show-icon :title="trainingError" />
      <el-alert v-if="activeTraining" type="info" :closable="false" show-icon
                :title="`训练进行中：${activeTraining.training_run_id}`"
                :description="`${activeTraining.phase || '—'} · ${activeTraining.status}`" />
    </PanelCard>

    <PanelCard title="模型版本注册表" :subtitle="`${models.length} 个版本`" :loading="loading"
               :empty="!models.length" empty-text="暂无已注册模型" flush>
      <div class="scroll-x">
        <table class="quant-table">
          <thead><tr><th>版本</th><th>状态</th><th>AUC</th><th>RankIC</th><th>样本</th><th>训练截止</th><th>训练窗口</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="item in models" :key="item.model_version">
              <td>
                <div class="mono">{{ item.model_version }}</div>
                <div class="mono muted artifact">{{ (item.artifact_sha256 || '').slice(0, 18) }}…</div>
              </td>
              <td><StatusTag :status="modelStatus(item)" :label="active?.model_version === item.model_version ? 'ACTIVE' : item.status || 'READY'" /></td>
              <td class="mono">{{ formatNumber(item.metrics?.test_auc, 4) }}</td>
              <td class="mono">{{ formatNumber(item.metrics?.test_rank_ic, 4) }}</td>
              <td class="mono">{{ formatNumber(item.metrics?.test_n, 0) }}</td>
              <td class="mono muted">{{ item.training_end_date_upper_bound || '—' }}</td>
              <td class="mono muted">
                <div>{{ windowRange(item.training_data_window, 'train') }}</div>
                <div class="artifact">V {{ windowRange(item.training_data_window, 'valid') }}</div>
              </td>
              <td>
                <el-button size="small" text type="primary"
                           :disabled="active?.model_version === item.model_version"
                           :loading="busy === item.model_version" @click="activate(item.model_version)">设为当前</el-button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>

    <PanelCard title="训练记录" :subtitle="`${training.length} 条`" :empty="!training.length" empty-text="暂无训练记录">
      <div class="training-list">
        <div v-for="item in training" :key="item.training_run_id" class="training-row">
          <div>
            <strong class="mono">{{ item.training_run_id }}</strong>
            <div class="muted small">{{ formatDateTime(item.started_at) }} → {{ formatDateTime(item.completed_at) }} · {{ item.model_version || '—' }}</div>
          </div>
          <StatusTag :status="item.status" />
          <span class="mono small">{{ item.phase || '—' }}</span>
          <span class="mono small">AUC {{ formatNumber(item.metrics?.test_auc, 4) }}</span>
          <span class="mono small">RankIC {{ formatNumber(item.metrics?.test_rank_ic, 4) }}</span>
          <span class="mono small">{{ windowRange(trainingWindow(item), 'train') }}</span>
          <span class="mono muted small">{{ item.error || '' }}</span>
        </div>
      </div>
    </PanelCard>
  </div>
</template>

<style scoped>
.page h1 { margin: 6px 0 4px; font-size: 24px; }
.page p { margin: 0; font-size: 12px; }
.train-form { display: flex; align-items: end; flex-wrap: wrap; gap: 12px; }
.field { display: flex; flex-direction: column; gap: 6px; }
.note { margin-top: 12px; }
.artifact { font-size: 10px; margin-top: 2px; }
.window-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.window-grid div { display: flex; flex-direction: column; gap: 4px; }
.window-grid strong { font-size: 12px; }
.training-list { display: flex; flex-direction: column; }
.training-row { display: grid; grid-template-columns: minmax(0, 1.8fr) 90px 90px 100px 110px 150px minmax(0, 1fr); gap: 10px; align-items: center; padding: 10px 0; border-top: 1px solid var(--border-color); font-size: 11px; }
.training-row:first-child { border-top: 0; }
.small { font-size: 10.5px; }
@media (max-width: 1000px) { .training-row { grid-template-columns: 1fr 1fr; } .window-grid { grid-template-columns: 1fr 1fr; } }
</style>
