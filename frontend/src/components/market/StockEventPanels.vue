<script setup lang="ts">
import { computed, watch } from 'vue'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import ChanSignalCard from './ChanSignalCard.vue'
import { getStockSignals, type FunnelSignalRow } from '../../api/strategies/funnel'
import { getChart, type VpaAlert, type VpaChart, type VpaEvent } from '../../api/strategies/vpa'
import type { ChanChart } from '../../api/strategies/chan'
import { useAsync } from '../../shared/composables/useAsync'
import { formatNumber } from '../../shared/utils/format'
import { shiftDays, todayIso } from '../../shared/utils/dates'
import {
  alertDetail, alertSeverityLabels, directionLabels, eventKindLabels, eventStatusLabels, label,
} from '../../shared/utils/eventLabels'

const props = defineProps<{
  security: string
  start: string
  end: string
  /** 与上方 K 线同一次 `/chan/chart` 请求的结果（口径随 K 线复权）。 */
  chan?: ChanChart | null
  chanLoading?: boolean
  chanError?: string | null
}>()

const emit = defineEmits<{ 'open-funnel-run': [runId: string] }>()

const signalLabels: Record<string, string> = { buy: '买入', watch: '观察', skip: '跳过' }

const funnel = useAsync<FunnelSignalRow[]>(signal =>
  props.security ? getStockSignals(props.security, { limit: 100 }, signal) : Promise.resolve([]))

const vpa = useAsync<VpaChart | null>(signal => {
  if (!props.security) return Promise.resolve(null)
  const window = vpaWindow()
  return getChart({
    security_id: props.security,
    start_date: window.start,
    end_date: window.end,
    mode: 'retrospective_reconstruction',
  }, signal)
})

const signals = computed(() => [...(funnel.data.value ?? [])]
  .sort((left, right) => String(right.as_of_date ?? '').localeCompare(String(left.as_of_date ?? ''))))
const allEvents = computed<VpaEvent[]>(() => vpa.data.value?.analysis?.events ?? [])
const events = computed(() => [...allEvents.value]
  .sort((left, right) => String(right.observed_on ?? '').localeCompare(String(left.observed_on ?? '')))
  .slice(0, 100))
const alerts = computed<VpaAlert[]>(() => [...(vpa.data.value?.analysis?.outlook?.alerts?.items ?? [])]
  .sort((left, right) => String(right.observed_on ?? '').localeCompare(String(left.observed_on ?? ''))))
const vpaStatus = computed(() => vpa.data.value?.analysis?.status || vpa.data.value?.status || 'unavailable')
const funnelSubtitle = computed(() => signals.value.length
  ? `${signals.value.length} 条信号 · 按扫描日倒序`
  : '策略信号时间轴')
const vpaSubtitle = computed(() => {
  const parts = [
    `${allEvents.value.length} 条事件`,
    `${alerts.value.length} 条提醒`,
    `窗口 ${vpaWindow().start} → ${vpaWindow().end}`,
  ]
  if (allEvents.value.length > events.value.length) parts.push(`显示最近 ${events.value.length} 条`)
  if (vpa.data.value?.coverage === 'partial') parts.push('快照部分覆盖')
  return parts.join(' · ')
})
const vpaUnavailable = computed(() => {
  const chart = vpa.data.value
  return Boolean(chart && (chart.status === 'unavailable' || chart.analysis?.status === 'unavailable'))
})
const vpaErrorText = computed(() => {
  // 优先展示服务端给出的真实原因（例如数据加载超时），不能一律归因于快照不足
  const serverReason = String(vpa.data.value?.error || '').trim()
  const reason = serverReason
    ? `VPA 量价分析不可用：${serverReason}`
    : 'VPA 量价分析不可用：当前快照不足以完成至少 120 根已完成 K 线的分析。请检查 VPA 快照覆盖，或先扩大上方 K 线窗口。'
  if (vpaUnavailable.value && !allEvents.value.length && !alerts.value.length) return reason
  const message = vpa.error.value
  if (!message) return ''
  if (/422|unprocessable|unavailable/i.test(message)) return reason
  if (/500|internal server/i.test(message)) {
    return `VPA 分析服务返回错误：${message}；上方 K 线与不复权行情不受影响。`
  }
  return message
})

function vpaWindow(): { start: string; end: string } {
  const end = props.end || todayIso()
  const oneYearAgo = shiftDays(end, -365)
  const start = props.start && props.start < oneYearAgo ? props.start : oneYearAgo
  return { start, end }
}

function signalText(value: unknown): string {
  return value ? (signalLabels[String(value)] ?? String(value)) : '—'
}

function signalTone(value: unknown): string {
  if (value === 'buy') return 'up'
  if (value === 'watch') return 'flat'
  return 'muted'
}

function directionClass(value: unknown): string {
  if (value === 'bullish') return 'up'
  if (value === 'bearish') return 'down'
  return 'flat'
}

function eventVolume(event: VpaEvent): number | null {
  const evidence = event.evidence as Record<string, unknown> | undefined
  const value = evidence?.relative_volume
  return typeof value === 'number' ? value : null
}

function alertTone(severity: string): 'danger' | 'warning' | 'info' {
  if (severity === 'critical') return 'danger'
  if (severity === 'warning') return 'warning'
  return 'info'
}

function openRun(row: FunnelSignalRow): void {
  if (!row.run_id) return
  emit('open-funnel-run', row.run_id)
}

watch(
  [() => props.security, () => props.start, () => props.end],
  () => {
    void funnel.run()
    void vpa.run()
  },
  { immediate: true },
)
</script>

<template>
  <div class="stock-events">
    <PanelCard title="漏斗时间轴" :subtitle="funnelSubtitle" compact-state
               :loading="funnel.loading.value" :error="funnel.error.value"
               :empty="!signals.length" empty-text="该证券暂无漏斗历史" @retry="funnel.run">
      <div class="timeline">
        <button v-for="row in signals" :key="row.run_id" type="button" class="timeline-card"
                :title="`运行 ${row.run_id || '—'}`" :disabled="!row.run_id" @click="openRun(row)">
          <span class="mono timeline-date">{{ row.as_of_date || '—' }}</span>
          <span class="badge" :class="signalTone(row.signal)">{{ signalText(row.signal) }}</span>
          <strong class="mono">{{ formatNumber(row.scores?.total, 2) }}</strong>
          <span class="muted timeline-sector">{{ row.sector || '—' }}</span>
          <span class="row timeline-meta">
            <StatusTag v-if="row.run_status" :status="row.run_status" />
            <span class="mono muted">{{ row.run_id?.slice(0, 8) }}</span>
          </span>
        </button>
      </div>
    </PanelCard>

    <PanelCard title="VPA 事件日志" :subtitle="vpaSubtitle" compact-state
               :loading="vpa.loading.value" :error="vpaErrorText"
               :empty="!events.length && !alerts.length" empty-text="当前分析窗口没有 VPA 事件"
               @retry="vpa.run">
      <template #extra>
        <StatusTag v-if="vpa.data.value" :status="vpaStatus" />
        <span v-if="vpa.data.value?.snapshot_id" class="mono muted">
          快照 {{ vpa.data.value.snapshot_id.slice(0, 8) }}
        </span>
      </template>

      <div v-if="alerts.length" class="alert-list">
        <div v-for="alert in alerts" :key="alert.alert_id" class="alert-row">
          <div class="row alert-head">
            <el-tag size="small" :type="alertTone(alert.severity)" effect="plain">
              {{ label(alertSeverityLabels, alert.severity) }}
            </el-tag>
            <span class="mono muted">{{ alert.observed_on }}</span>
            <span class="mono" :class="directionClass(alert.direction)">
              {{ label(directionLabels, alert.direction) }}
            </span>
            <span class="alert-kind">{{ label(eventKindLabels, alert.kind) }}</span>
          </div>
          <p class="alert-message">{{ alert.message }}</p>
          <p class="mono muted alert-detail">{{ alertDetail(alert as unknown as Record<string, unknown>) }}</p>
          <p v-if="alert.action" class="muted alert-action">{{ alert.action }}</p>
        </div>
      </div>

      <div v-if="events.length" class="scroll-x event-scroll">
        <table class="quant-table">
          <thead>
            <tr><th>观察日</th><th>类型</th><th>方向</th><th>状态</th><th>量比</th><th>确认日</th><th>来源</th></tr>
          </thead>
          <tbody>
            <tr v-for="(event, index) in events" :key="`${event.event_id}-${index}`">
              <td class="mono">{{ event.observed_on || '—' }}</td>
              <td>{{ label(eventKindLabels, event.kind) }}</td>
              <td><span :class="directionClass(event.direction)">{{ label(directionLabels, event.direction) }}</span></td>
              <td>{{ label(eventStatusLabels, event.status) }}</td>
              <td class="mono">{{ formatNumber(eventVolume(event), 3) }}</td>
              <td class="mono muted">{{ event.confirmed_on || '—' }}</td>
              <td class="mono muted">{{ event.reference || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-else class="muted no-events">当前窗口没有逐日量价事件。</p>

      <p class="muted vpa-note">
        VPA 日志独立按近一年窗口加载，以满足至少 120 根已完成 K 线；上方 K 线窗口不受影响。
        事件与提醒只展示后端分析结果，不补造方向或概率。
      </p>
    </PanelCard>

    <ChanSignalCard :chan="chan ?? null" :loading="chanLoading" :error="chanError" />
  </div>
</template>

<style scoped>
.stock-events {
  display: grid;
  gap: 16px;
  min-width: 0;
}

.timeline {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding-bottom: 4px;
}

.timeline-card {
  flex: 0 0 auto;
  min-width: 148px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
}

.timeline-card:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-hover);
}

.timeline-card:disabled {
  cursor: default;
}

.timeline-date { font-size: 11px; color: var(--text-secondary); }
.timeline-sector { font-size: 10.5px; max-width: 130px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.timeline-meta { gap: 6px; align-items: center; flex-wrap: wrap; }

.event-scroll { max-height: 360px; overflow: auto; }

.alert-list {
  display: grid;
  gap: 8px;
  margin-bottom: 14px;
}

.alert-row {
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}

.alert-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.alert-kind { font-size: 12px; color: var(--text-primary); }
.alert-message { margin: 6px 0 0; font-size: 12px; line-height: 1.6; }
.alert-detail { margin: 4px 0 0; font-size: 10.5px; }
.alert-action { margin: 4px 0 0; font-size: 11px; }

.no-events { margin: 4px 0 0; font-size: 11.5px; }
.vpa-note { margin: 12px 0 0; font-size: 10.5px; line-height: 1.7; }
</style>
