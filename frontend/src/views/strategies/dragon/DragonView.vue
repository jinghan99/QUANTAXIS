<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import DragonInsightPanels from '../../../components/strategies/dragon/DragonInsightPanels.vue'
import {
  getCandidates, getDefaults, getInsight, getRun, listRuns, submitScan,
  type DragonCandidate, type DragonDefaults, type DragonEvent, type DragonFiltered,
  type DragonInsight, type DragonRun,
} from '../../../api/strategies/dragon'
import { errorMessage } from '../../../shared/api/client'
import { formatCompact, formatNumber, formatPercent, formatPrice } from '../../../shared/utils/format'

const defaults = ref<DragonDefaults | null>(null)
const run = ref<DragonRun | null>(null)
const runId = ref('')
const candidates = ref<DragonCandidate[]>([])
const events = ref<DragonEvent[]>([])
const filtered = ref<DragonFiltered[]>([])
const selected = ref<DragonCandidate | null>(null)
const insight = ref<DragonInsight | null>(null)
const loading = ref(false)
const scanning = ref(false)
const insightLoading = ref(false)
const error = ref<string | null>(null)
const insightError = ref<string | null>(null)
const asOf = ref('')
let timer: number | null = null

const stageLabels: Record<string, string> = {
  candidate: '候选', leader: '龙头', top_risk: '顶部风险',
  second_wave_watch: '第二春观察', second_wave_triggered: '第二春启动',
  filtered: '已过滤',
}
const eventLabels: Record<string, string> = {
  leader_first: '龙头首板', top_risk: '顶部风险',
  second_wave_trigger: '第二春启动', second_wave_watch: '第二春观察',
}
function label(map: Record<string, string>, value: string | undefined): string {
  return value ? (map[value] ?? value) : '—'
}

function stopPolling(): void {
  if (timer !== null) {
    window.clearTimeout(timer)
    timer = null
  }
}

function schedulePoll(): void {
  stopPolling()
  timer = window.setTimeout(() => void poll(), 1500)
}

async function loadDefaults(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    defaults.value = await getDefaults()
    asOf.value = defaults.value.as_of ?? ''
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

/** 首次进入加载最近一次运行：调度或上次扫描的结果不必等用户再点一次。 */
async function loadLatestRun(): Promise<void> {
  try {
    const response = await listRuns(1)
    const latest = response.items?.[0]
    if (!latest) return
    runId.value = latest.run_id
    run.value = latest
    if (!asOf.value) asOf.value = latest.as_of ?? ''
    if (['completed', 'partial'].includes(latest.status)) {
      await loadCandidates()
    } else if (['queued', 'running'].includes(latest.status)) {
      scanning.value = true
      schedulePoll()
    }
  } catch (err) {
    // 历史运行读取失败不影响默认参数展示，但必须可见
    error.value = errorMessage(err)
  }
}

async function startScan(): Promise<void> {
  scanning.value = true
  error.value = null
  candidates.value = []
  events.value = []
  filtered.value = []
  selected.value = null
  insight.value = null
  stopPolling()
  try {
    const response = await submitScan({ scope: 'all', as_of: asOf.value || undefined })
    runId.value = response.run_id
    run.value = response.run
    schedulePoll()
  } catch (err) {
    scanning.value = false
    error.value = errorMessage(err)
  }
}

async function poll(): Promise<void> {
  if (!runId.value) return
  try {
    const response = await getRun(runId.value)
    run.value = response.run
    if (['completed', 'partial', 'failed', 'cancelled'].includes(response.run.status)) {
      stopPolling()
      await loadCandidates()
    } else {
      schedulePoll()
    }
  } catch (err) {
    stopPolling()
    scanning.value = false
    error.value = errorMessage(err)
  }
}

async function loadCandidates(): Promise<void> {
  if (!runId.value) return
  try {
    const response = await getCandidates(runId.value)
    run.value = response.run
    candidates.value = response.items
    events.value = response.events
    filtered.value = response.filtered ?? []
    if (candidates.value.length) {
      await select(candidates.value[0])
    }
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    scanning.value = false
  }
}

async function select(row: DragonCandidate): Promise<void> {
  selected.value = row
  insightLoading.value = true
  insightError.value = null
  try {
    insight.value = await getInsight(row.security_id, {
      as_of: run.value?.as_of ?? undefined,
      name: row.name ?? undefined,
      board_name: row.board_name ?? undefined,
      run_id: runId.value || undefined,
    })
  } catch (err) {
    insight.value = null
    insightError.value = errorMessage(err)
  } finally {
    insightLoading.value = false
  }
}

onMounted(async () => {
  await loadDefaults()
  await loadLatestRun()
})
onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="dragon-view">
    <section class="page-head">
      <div>
        <h1>龙头战法</h1>
        <p class="muted">行情开关 → 最题材 → 龙头候选 → 顶部风险 → 第二春；只读研究，不接交易。</p>
      </div>
      <div class="actions">
        <el-input v-model="asOf" placeholder="YYYY-MM-DD（可选）" style="width: 170px" />
        <el-button type="primary" :loading="scanning" @click="startScan">开始扫描</el-button>
        <el-button :loading="loading" @click="loadDefaults">刷新默认</el-button>
      </div>
    </section>

    <el-alert v-if="error" type="error" :closable="false" show-icon :title="error" />
    <el-alert v-if="run?.error" type="error" :closable="false" show-icon
              :title="`扫描失败：${run.error}`" />
    <el-alert v-if="run?.diagnostics?.length" type="warning" :closable="false" show-icon
              :title="run.diagnostics.join('；')" />
    <el-alert v-if="run?.pit_warnings?.length" type="info" :closable="false" show-icon
              :title="run.pit_warnings.join('；')" />

    <div class="stat-row">
      <StatCard label="数据日" :value="run?.as_of || defaults?.as_of || '—'" tone="primary" />
      <StatCard label="行情状态" :value="run?.regime_label || '—'"
                :hint="run?.regime_state || '尚未扫描'" />
      <StatCard label="候选数" :value="formatNumber(run?.candidate_count ?? 0, 0)" />
      <StatCard label="事件数" :value="formatNumber(run?.event_count ?? 0, 0)" />
      <StatCard label="过滤数" :value="formatNumber(run?.filtered_count ?? filtered.length, 0)" />
      <StatCard label="板块口径" :value="run?.board_pit ? 'PIT' : (run?.board_basis ? '快照' : '—')"
                :hint="run?.board_basis || ''" />
      <StatCard label="运行状态" :value="run?.status || '未运行'" :hint="run?.phase || ''" />
    </div>

    <PanelCard title="龙头候选" :subtitle="`${candidates.length} 只 · 点击行查看四区块`"
               :loading="scanning || loading" :error="error"
               :empty="!scanning && !loading && !error && !candidates.length"
               empty-text="尚未扫描或没有候选">
      <el-table :data="candidates" size="small" height="360" highlight-current-row
                @row-click="select">
        <el-table-column prop="rank" label="#" width="52" />
        <el-table-column label="证券" min-width="170">
          <template #default="{ row }">
            <SecurityTag :security-id="row.security_id" :name="row.name" />
          </template>
        </el-table-column>
        <el-table-column prop="board_name" label="板块" min-width="120" />
        <el-table-column label="分数" width="90">
          <template #default="{ row }">{{ formatNumber(row.score, 4) }}</template>
        </el-table-column>
        <el-table-column label="阶段" width="110">
          <template #default="{ row }">
            <StatusTag :status="row.stage" :label="label(stageLabels, row.stage)" />
          </template>
        </el-table-column>
        <el-table-column label="涨幅" width="90">
          <template #default="{ row }">{{ formatPercent(row.metrics?.ret) }}</template>
        </el-table-column>
        <el-table-column label="连板" width="70">
          <template #default="{ row }">{{ row.metrics?.consec_limit ?? 0 }}</template>
        </el-table-column>
        <el-table-column label="成交额" width="110">
          <template #default="{ row }">{{ formatCompact(row.metrics?.amount) }}</template>
        </el-table-column>
        <el-table-column label="顶部风险" width="100">
          <template #default="{ row }">
            {{ row.top_risk?.risk_score == null ? '—' : formatPercent(row.top_risk.risk_score) }}
          </template>
        </el-table-column>
        <el-table-column label="第二春" width="100">
          <template #default="{ row }">{{ row.second_wave?.state || '—' }}</template>
        </el-table-column>
      </el-table>
    </PanelCard>

    <PanelCard v-if="filtered.length" title="流动性过滤"
               :subtitle="`${filtered.length} 只 · 未进入候选`">
      <el-table :data="filtered" size="small" height="220">
        <el-table-column label="证券" min-width="170">
          <template #default="{ row }">
            <SecurityTag :security-id="row.security_id" :name="row.name" />
          </template>
        </el-table-column>
        <el-table-column prop="board_name" label="板块" min-width="120" />
        <el-table-column label="20日均额" width="120">
          <template #default="{ row }">{{ formatCompact(row.amount_ma20) }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="160" />
      </el-table>
    </PanelCard>

    <PanelCard v-if="events.length" title="扫描事件" :subtitle="`${events.length} 条`">
      <ul class="event-list">
        <li v-for="event in events" :key="event.event_id">
          <strong>{{ event.event_date }}</strong>
          <span>{{ event.name || event.security_id }}</span>
          <span class="muted">{{ label(eventLabels, event.event_type) }} · {{ event.reason }}</span>
        </li>
      </ul>
    </PanelCard>

    <div v-if="selected" class="selection-head">
      <h2>{{ selected.name || selected.security_id }}</h2>
      <span class="muted">{{ selected.security_id }} · {{ selected.board_name }} ·
        {{ formatPrice(selected.metrics?.close) }}</span>
      <span v-if="insight?.signal_basis" class="muted">
        信号口径：{{ insight.signal_basis === 'dragon_events' ? '龙头事件' : '通用涨停/第二春' }}
      </span>
    </div>
    <DragonInsightPanels v-if="selected" :insight="insight" :loading="insightLoading"
                         :error="insightError" />

    <PanelCard v-if="defaults" title="数据边界" subtitle="明确列出当前未采集字段">
      <el-table :data="defaults.unavailable" size="small">
        <el-table-column prop="field" label="字段" width="140" />
        <el-table-column prop="label" label="名称" width="140" />
        <el-table-column prop="reason" label="原因" />
      </el-table>
      <p class="muted">{{ defaults.methodology.join('；') }}</p>
    </PanelCard>
  </div>
</template>

<style scoped>
.dragon-view { display: grid; gap: 16px; padding: 8px; }
.page-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.page-head h1 { margin: 0 0 4px; font-size: 22px; }
.actions { display: flex; align-items: center; gap: 8px; }
.stat-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
.event-list { margin: 0; padding-left: 18px; display: grid; gap: 6px; }
.selection-head h2 { margin: 0; font-size: 18px; }
.muted { color: var(--el-text-color-secondary); font-size: 12px; }
</style>
