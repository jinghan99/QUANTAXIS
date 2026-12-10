<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import PanelCard from '../../shared/components/PanelCard.vue'
import LineChart from '../../shared/components/LineChart.vue'
import { getBoardFlowHistory, type BoardFlowHistoryResponse } from '../../api/market'
import { useAsync } from '../../shared/composables/useAsync'
import { formatCompact } from '../../shared/utils/format'

const props = defineProps<{ boardCode: string }>()

const days = ref(30)
const history = useAsync<BoardFlowHistoryResponse>(signal => getBoardFlowHistory({
  boardCode: props.boardCode,
  days: days.value,
}, signal))

const data = computed(() => history.data.value)
const status = computed(() => data.value?.status ?? 'unavailable')
const repeated = computed(() => status.value === 'repeated')
const unavailable = computed(() => status.value === 'unavailable')
const chartPoints = computed(() => {
  if (status.value !== 'available') return []
  return (data.value?.points ?? [])
    .filter(point => point.net_inflow !== null)
    .map(point => ({ time: point.date, value: (point.net_inflow as number) / 1e8 }))
})
const latest = computed(() => data.value?.summary.latest ?? null)
const streakLabel = computed(() => {
  if (!data.value) return '—'
  if (data.value.streak === null) return '—'
  return `${data.value.streak} 天`
})
const streakHint = computed(() => {
  const value = data.value?.streak_status
  if (value === 'repeated') return '来源重复值，不可计算'
  if (value === 'unavailable') return '快照不足或缺失'
  return '截至最新快照'
})
const cardState = computed(() => {
  if (history.loading.value && !data.value) return 'loading'
  if (history.error.value && !data.value) return 'error'
  if (!data.value || !data.value.points.length) return 'empty'
  return 'ready'
})

function setDays(value: string | number | boolean | undefined): void {
  days.value = Number(value ?? 30)
  void history.run()
}

function reload(): void {
  void history.run()
}

onMounted(reload)
watch(() => props.boardCode, reload)
</script>

<template>
  <PanelCard title="资金流历史" :subtitle="`近 ${days} 个快照 · 单位亿元 · 不插值`"
             :loading="cardState === 'loading'" :error="cardState === 'error' ? history.error.value : null"
             :empty="cardState === 'empty'" empty-text="该板块暂无资金流历史"
             @retry="reload">
    <template #extra>
      <el-radio-group :model-value="days" size="small" @change="setDays">
        <el-radio-button :value="30">30 日</el-radio-button>
        <el-radio-button :value="60">60 日</el-radio-button>
        <el-radio-button :value="120">120 日</el-radio-button>
      </el-radio-group>
    </template>

    <el-alert v-if="repeated" type="warning" :closable="false" show-icon
              :title="data?.reason || '来源在多个快照中返回相同资金流值，趋势不可用。'" />
    <el-alert v-else-if="unavailable" type="info" :closable="false" show-icon
              :title="data?.reason || '资金流快照不足，无法形成历史。'" />

    <div class="history-stats">
      <div class="mini-stat">
        <span class="mini-label">最新净流入</span>
        <span class="mini-value mono">{{ latest ? formatCompact(latest.net_inflow) : '—' }}</span>
        <span class="muted mono">{{ latest?.date || '—' }}</span>
      </div>
      <div class="mini-stat">
        <span class="mini-label">区间最大 / 最小</span>
        <span class="mini-value mono">
          {{ formatCompact(data?.summary.max_inflow) }} / {{ formatCompact(data?.summary.min_inflow) }}
        </span>
        <span class="muted mono">{{ data?.observations ?? 0 }} 个快照 · {{ data?.distinct_values ?? 0 }} 个不同值</span>
      </div>
      <div class="mini-stat">
        <span class="mini-label">连续净流入</span>
        <span class="mini-value mono">{{ streakLabel }}</span>
        <span class="muted">{{ streakHint }}</span>
      </div>
      <div class="mini-stat">
        <span class="mini-label">区间合计</span>
        <span class="mini-value mono">{{ formatCompact(data?.summary.net_inflow_sum) }}</span>
        <span class="muted">{{ unavailable || repeated ? '不可用' : '仅统计已采集快照' }}</span>
      </div>
    </div>

    <LineChart v-if="status === 'available' && chartPoints.length"
               :points="chartPoints" :height="220"
               :tone="(latest?.net_inflow ?? 0) >= 0 ? 'up' : 'down'" />

    <ul v-if="data?.notes.length" class="history-notes">
      <li v-for="note in data.notes" :key="note">{{ note }}</li>
    </ul>
  </PanelCard>
</template>

<style scoped>
.history-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
  margin: var(--space-3) 0;
}

.mini-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.mini-label {
  font-size: 11px;
  color: var(--text-secondary);
}

.mini-value {
  font-size: 15px;
  color: var(--text-primary);
}

.mini-stat .muted {
  font-size: 10px;
}

.history-notes {
  margin: var(--space-2) 0 0;
  padding-left: 16px;
  font-size: 11px;
  color: var(--text-muted);
  line-height: 1.7;
}

@media (max-width: 860px) {
  .history-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
