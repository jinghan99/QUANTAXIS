<script setup lang="ts">
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import type { VpaScanRun, VpaScanSummary } from '../../../api/strategies/vpa'
import { formatNumber, formatPercent } from '../../../shared/utils/format'

withDefaults(defineProps<{
  run: VpaScanRun | null
  scans: VpaScanSummary[]
  loading?: boolean
  error?: string | null
  triggering?: boolean
  activeSecurity?: string
  timeframe?: 'day' | '60min'
}>(), {
  loading: false,
  error: null,
  triggering: false,
  activeSecurity: '',
  timeframe: 'day',
})

const emit = defineEmits<{
  select: [securityId: string]
  trigger: []
  'timeframe-change': [timeframe: 'day' | '60min']
}>()

function onTimeframeChange(value: string | number | boolean | undefined): void {
  emit('timeframe-change', value === '60min' ? '60min' : 'day')
}

const biasLabels: Record<string, string> = {
  bullish: '偏多', bearish: '偏空', neutral: '中性', undetermined: '未定',
}
const strengthLabels: Record<string, string> = {
  strong: '强', moderate: '中', weak: '弱', conflicting: '多空冲突',
}

function biasLabel(value: unknown): string {
  return biasLabels[String(value ?? '')] ?? String(value ?? '—')
}

function strengthLabel(value: unknown): string {
  return strengthLabels[String(value ?? '')] ?? String(value ?? '—')
}

function progressText(run: VpaScanRun): string {
  const total = Number(run.total || 0)
  const processed = Number(run.processed || 0)
  return total ? `${processed}/${total} · ${formatNumber((processed / total) * 100, 1)}%` : '—'
}
</script>

<template>
  <PanelCard :title="timeframe === '60min' ? '全市场60分钟扫描' : '全市场日线扫描'"
             :subtitle="timeframe === '60min' ? '60分钟量价事件 · 研究用途，不是推荐' : '每日量价分析 · 研究用途，不是推荐'"
             :loading="loading" :error="error" :empty="!scans.length && !run"
             empty-text="尚无扫描结果；对应级别采集完成后自动运行">
    <template #extra>
      <el-radio-group :model-value="timeframe" size="small" @change="onTimeframeChange">
        <el-radio-button value="day">日线</el-radio-button>
        <el-radio-button value="60min">60分钟</el-radio-button>
      </el-radio-group>
      <el-button size="small" :loading="triggering" @click="emit('trigger')">立即扫描</el-button>
    </template>
    <div v-if="run" class="scan-run">
      <div class="row scan-run-row">
        <span class="eyebrow">扫描批次</span>
        <StatusTag :status="run.status" />
        <span class="mono muted">{{ run.as_of_date }}</span>
        <span class="muted">
          成功 {{ formatNumber(run.succeeded, 0) }} · 失败 {{ formatNumber(run.failed, 0) }} ·
          不可用 {{ formatNumber(run.unavailable, 0) }} · 共 {{ formatNumber(run.total, 0) }}
        </span>
        <span class="muted mono" v-if="run.elapsed_seconds !== undefined">
          {{ formatNumber(run.elapsed_seconds, 1) }}s
        </span>
        <span class="muted mono" v-if="['queued', 'running', 'saving'].includes(run.status)">
          {{ progressText(run) }}
        </span>
      </div>
      <p v-if="run.reasons?.length" class="muted scan-reason">{{ run.reasons[0] }}</p>
    </div>
    <div class="scan-list">
      <button v-for="item in scans" :key="item.security_id" type="button" class="scan-item"
              :class="{ active: item.security_id === activeSecurity }"
              :title="`切换到 ${item.security_id} 查看量价图谱`"
              @click="emit('select', item.security_id)">
        <span class="scan-identity">
          <span class="mono">{{ item.security_id }}</span>
          <span class="scan-name">{{ item.name || '名称未采集' }}</span>
        </span>
        <span class="scan-bias" :class="item.bias === 'bullish' ? 'up' : item.bias === 'bearish' ? 'down' : 'flat'">
          {{ biasLabel(item.bias) }}
        </span>
        <span class="muted scan-detail">
          {{ strengthLabel(item.evidence_strength) }} ·
          警示 {{ item.alerts?.warning ?? 0 }} · 事件 {{ item.event_count ?? 0 }}
        </span>
        <span class="scan-close mono">
          {{ formatNumber(item.last_close, 2) }}
          <span class="muted">{{ item.bar_time || item.bar_date || '—' }}</span>
        </span>
      </button>
    </div>
    <p class="muted scan-note">
      {{ timeframe === '60min' ? '扫描使用最近 60 个自然日的 60 分钟 bar；' : '扫描使用最近 420 个自然日的日线；' }}
      结果仅用于研究筛选，不构成收益预测或交易信号。
      <span v-if="scans.length && timeframe === 'day'">首行概率：{{ formatPercent(scans[0].probability?.up_probability) }}</span>
    </p>
  </PanelCard>
</template>

<style scoped>
.scan-run {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-bottom: 8px;
  margin-bottom: 8px;
  border-bottom: 1px solid var(--border-color);
}

.scan-run-row {
  gap: 8px;
  font-size: 11px;
}

.scan-reason {
  font-size: 11px;
}

.scan-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 6px;
  max-height: 330px;
  overflow: auto;
}

.scan-item {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
}

.scan-item:hover,
.scan-item.active {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
}

.scan-identity {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  font-size: 12px;
}

.scan-name {
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.scan-bias {
  font-size: 12px;
  font-weight: 600;
}

.scan-detail {
  font-size: 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.scan-close {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  font-size: 11px;
}

.scan-note {
  margin: 8px 0 0;
  font-size: 10px;
  line-height: 1.5;
}
</style>
