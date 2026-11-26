<script setup lang="ts">
/**
 * K 线详情「缠论信号」卡片：轻量只读，数据来自页面已加载的 `/chan/chart`。
 *
 * 不在这里重复请求 insight（回测/概率重）；只展示结构摘要与买卖点，
 * 状态判定与后端 `QAStrategy/chan/insight.py` 保持一致：
 * `dt_confirm` 不晚于最后一根已完成 bar 才算已确认。
 */
import { computed } from 'vue'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import { formatNumber, formatPrice } from '../../shared/utils/format'
import {
  chanDirectionLabels, chanGradeLabels, chanLabel, chanSignalLabels, chanStatusLabels,
} from '../../shared/utils/chanLabels'
import type { ChanChart, ChanSignal } from '../../api/strategies/chan'

const props = withDefaults(defineProps<{
  chan?: ChanChart | null
  loading?: boolean
  error?: string | null
}>(), {
  chan: null,
  loading: false,
  error: null,
})

const meta = computed(() => props.chan?.meta ?? null)
const lastBar = computed(() => props.chan?.bars?.at(-1)?.dt?.slice(0, 10) ?? '')
const signals = computed<ChanSignal[]>(() => [...(props.chan?.signals ?? [])]
  .sort((left, right) => String(right.dt_confirm ?? right.dt ?? '')
    .localeCompare(String(left.dt_confirm ?? left.dt ?? '')))
  .slice(0, 20))
const latest = computed(() => signals.value[0] ?? null)
const adjustment = computed(() => meta.value?.adjustment || meta.value?.source?.adjustment || 'raw')
const adjustmentLabel = computed(() => adjustment.value === 'qfq' ? '前复权' : '不复权')
const structureWindow = computed(() => {
  const source = meta.value?.source
  if (source?.first_date && source?.last_date) {
    return `${source.first_date} → ${source.last_date}`
  }
  const bars = props.chan?.bars ?? []
  if (!bars.length) return '—'
  return `${bars[0].dt.slice(0, 10)} → ${bars[bars.length - 1].dt.slice(0, 10)}`
})
const subtitle = computed(() => {
  const count = props.chan?.signals?.length ?? 0
  return `${adjustmentLabel.value} · 结构窗口 ${structureWindow.value} · 买卖点 ${count}`
})
const state = computed(() => meta.value?.state ?? 'unavailable')
const empty = computed(() => !props.loading && !props.error && !signals.value.length)

function directionOf(signal: ChanSignal): string {
  return signal.direction > 0 ? 'bullish' : 'bearish'
}

function statusOf(signal: ChanSignal): string {
  const confirmed = signal.dt_confirm ? signal.dt_confirm.slice(0, 10) : ''
  if (confirmed && lastBar.value && confirmed <= lastBar.value) return 'confirmed'
  if (signal.status === 'confirmed' && !signal.dt_confirm) return 'confirmed'
  return 'pending'
}

function directionClass(value: string): string {
  return value === 'bullish' ? 'up' : value === 'bearish' ? 'down' : 'flat'
}

function day(value: string | null | undefined): string {
  return value ? value.slice(0, 10) : '—'
}
</script>

<template>
  <PanelCard title="缠论信号" :subtitle="subtitle" compact-state
             :loading="loading" :error="error" :empty="empty"
             empty-text="当前结构窗口没有缠论买卖点">
    <template #extra>
      <StatusTag v-if="chan" :status="state" />
      <span v-if="meta?.params_hash" class="mono muted">参数 {{ meta.params_hash.slice(0, 8) }}</span>
    </template>

    <div v-if="latest" class="chan-latest">
      <div class="row chan-latest-head">
        <span class="kind-badge" :class="directionClass(directionOf(latest))">
          {{ chanLabel(chanSignalLabels, latest.type) }}
        </span>
        <span class="mono" :class="directionClass(directionOf(latest))">
          {{ chanLabel(chanDirectionLabels, directionOf(latest)) }}
        </span>
        <span class="muted mono">观察 {{ day(latest.dt) }} · 确认 {{ day(latest.dt_confirm) }}</span>
        <span class="muted">{{ chanLabel(chanStatusLabels, statusOf(latest)) }}</span>
      </div>
      <p class="chan-latest-prices mono">
        触发 {{ formatPrice(latest.price_trigger) }} · 失效 {{ formatPrice(latest.price_invalidate) }}
        · 强度 {{ formatNumber(latest.strength, 2) }} · {{ chanLabel(chanGradeLabels, latest.grade) }}
      </p>
    </div>

    <div v-if="signals.length" class="scroll-x chan-signal-scroll">
      <table class="quant-table">
        <thead>
          <tr>
            <th>观察日</th><th>确认日</th><th>类型</th><th>方向</th><th>状态</th>
            <th>触发价</th><th>失效价</th><th>强度</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="signal in signals" :key="signal.uid">
            <td class="mono">{{ day(signal.dt) }}</td>
            <td class="mono muted">{{ day(signal.dt_confirm) }}</td>
            <td><span class="kind-badge" :class="directionClass(directionOf(signal))">{{ chanLabel(chanSignalLabels, signal.type) }}</span></td>
            <td :class="directionClass(directionOf(signal))">{{ chanLabel(chanDirectionLabels, directionOf(signal)) }}</td>
            <td>{{ chanLabel(chanStatusLabels, statusOf(signal)) }}</td>
            <td class="mono">{{ formatPrice(signal.price_trigger) }}</td>
            <td class="mono">{{ formatPrice(signal.price_invalidate) }}</td>
            <td class="mono">{{ formatNumber(signal.strength, 2) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <p v-if="meta?.notes?.length" class="chan-note">
      <span v-for="note in meta.notes" :key="note" class="muted">{{ note }}</span>
    </p>
    <p class="chan-note muted">
      结构按{{ adjustmentLabel }}日线计算（{{ structureWindow }}）；确认日按突破确认口径，
      待确认信号不作为成交依据。信号只展示后端结构识别结果，不是交易建议。
    </p>
  </PanelCard>
</template>

<style scoped>
.chan-latest {
  padding: 10px 12px;
  margin-bottom: 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}

.chan-latest-head {
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.chan-latest-prices {
  margin: 6px 0 0;
  font-size: 11.5px;
  line-height: 1.6;
}

.kind-badge {
  display: inline-block;
  padding: 0 6px;
  border: 1px solid currentColor;
  border-radius: var(--radius-sm);
  font-size: 11px;
}

.chan-signal-scroll {
  max-height: 300px;
  overflow: auto;
}

.chan-note {
  display: block;
  margin: 8px 0 0;
  font-size: 10.5px;
  line-height: 1.7;
}

.chan-note .muted + .muted::before {
  content: '；';
}
</style>
