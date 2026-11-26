<script setup lang="ts">
/** 信号消息列表：驾驶舱消息流与信号管理预览共用。 */
import SecurityTag from './SecurityTag.vue'
import { formatNumber, formatSigned } from '../utils/format'
import { eventKindLabels, label } from '../utils/eventLabels'
import type { SignalMessage } from '../../api/signals'

defineProps<{ items: SignalMessage[]; dense?: boolean }>()
const emit = defineEmits<{ open: [message: SignalMessage] }>()

const SEVERITY_LABELS: Record<string, string> = {
  info: '提示', warning: '警示', critical: '重要',
}
const SCOPE_LABELS: Record<string, string> = {
  position: '持仓', watchlist: '自选', other: '其他',
}

function severityLabel(item: SignalMessage): string {
  return SEVERITY_LABELS[item.severity] ?? item.severity
}

function scopeLabel(item: SignalMessage): string {
  return item.scope_label || SCOPE_LABELS[item.scope] || item.scope
}

/** 信号状态用渠道语义：缠论区分确认/待确认，VPA 是已观察事件，风控是已触发。 */
function stateHint(item: SignalMessage): string {
  if (item.channel === 'vpa') return item.confirmed_on ? '已确认' : '已观察'
  if (item.channel === 'risk') return '已触发'
  if (item.channel === 'funnel') return '已生成'
  if (item.confirmed_on) return '已确认'
  return item.observed_on ? '待确认' : '观察中'
}

function number(value: unknown, digits = 2): string {
  return formatNumber(value as number, digits)
}

function hints(item: SignalMessage): string[] {
  const metrics = item.metrics ?? {}
  const out: string[] = []
  if (item.channel === 'chan') {
    if (metrics.price_trigger != null) out.push(`触发 ${number(metrics.price_trigger)}`)
    if (metrics.price_invalidate != null) out.push(`失效 ${number(metrics.price_invalidate)}`)
    if (metrics.close != null) out.push(`收盘 ${number(metrics.close)}`)
  } else if (item.channel === 'vpa') {
    if (metrics.attention_score != null) out.push(`关注度 ${number(metrics.attention_score, 1)}`)
    if (Array.isArray(metrics.event_kinds) && metrics.event_kinds.length) {
      out.push(metrics.event_kinds.map(kind => label(eventKindLabels, kind, String(kind))).join('、'))
    }
    if (metrics.last_close != null) out.push(`收盘 ${number(metrics.last_close)}`)
  } else if (item.channel === 'risk') {
    if (metrics.close != null) out.push(`收盘 ${number(metrics.close)}`)
    if (metrics.average_price != null) out.push(`均价 ${number(metrics.average_price)}`)
    if (metrics.pnl_pct != null) {
      out.push(`盈亏 ${formatSigned(metrics.pnl_pct as number, 2)}%`)
    }
    if (metrics.stop_price != null) out.push(`止损 ${number(metrics.stop_price)}`)
    if (metrics.target_price != null) out.push(`止盈 ${number(metrics.target_price)}`)
  } else if (item.channel === 'funnel') {
    const scores = (metrics.scores ?? {}) as Record<string, unknown>
    if (scores.total != null) out.push(`综合 ${number(scores.total)}`)
    if (scores.probability != null) out.push(`概率 ${number(scores.probability)}`)
    if (metrics.sector) out.push(String(metrics.sector))
  }
  return out.slice(0, 4)
}
</script>

<template>
  <ul class="signal-list" :class="{ dense }">
    <li v-for="item in items" :key="item.message_id"
        class="signal-item" :class="[`is-${item.severity}`, { unread: !item.read_at }]">
      <span class="severity-bar" aria-hidden="true" />
      <div class="signal-body">
        <div class="signal-head">
          <span class="channel-chip" :class="`ch-${item.channel}`">{{ item.channel_label }}</span>
          <span class="signal-title">{{ item.title }}</span>
          <span class="severity-chip">{{ severityLabel(item) }}</span>
          <span v-if="!item.read_at" class="unread-dot" title="未读" />
        </div>
        <div class="signal-meta">
          <SecurityTag :security-id="item.security_id" :name="item.name" />
          <span class="scope-chip" :class="`sc-${item.scope}`">{{ scopeLabel(item) }}</span>
          <span class="mono muted">{{ item.signal_date }}</span>
          <span class="muted">{{ stateHint(item) }}</span>
          <span class="muted">数据日 {{ item.as_of }}</span>
        </div>
        <p class="signal-summary">{{ item.summary }}</p>
        <div v-if="hints(item).length" class="signal-metrics">
          <span v-for="hint in hints(item)" :key="hint" class="metric-chip">{{ hint }}</span>
        </div>
      </div>
      <div class="signal-actions">
        <el-button size="small" text type="primary" @click.stop="emit('open', item)">
          查看 →
        </el-button>
      </div>
    </li>
  </ul>
</template>

<style scoped>
.signal-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.signal-item {
  display: grid;
  grid-template-columns: 3px minmax(0, 1fr) auto;
  gap: 10px;
  padding: 9px 10px 9px 8px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  transition: border-color var(--transition), background var(--transition);
}

.signal-item:hover {
  border-color: var(--border-strong);
}

.signal-item.unread {
  background: rgba(41, 121, 255, 0.06);
}

.severity-bar {
  border-radius: 2px;
  background: var(--text-muted);
}

.signal-item.is-info .severity-bar { background: var(--color-info); }
.signal-item.is-warning .severity-bar { background: var(--color-warning); }
.signal-item.is-critical .severity-bar { background: var(--color-up); }

.signal-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.signal-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.signal-title {
  font-size: 13px;
  color: var(--text-primary);
  font-weight: 600;
}

.channel-chip,
.scope-chip,
.severity-chip,
.metric-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0 6px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-color);
  font-size: 10px;
  line-height: 1.8;
  color: var(--text-secondary);
  white-space: nowrap;
}

.channel-chip.ch-chan { border-color: rgba(41, 121, 255, 0.55); color: #8ab4ff; }
.channel-chip.ch-vpa { border-color: rgba(0, 229, 255, 0.45); color: var(--color-info); }
.channel-chip.ch-risk { border-color: rgba(255, 61, 113, 0.5); color: #ff7a9c; }
.channel-chip.ch-funnel { border-color: rgba(160, 120, 255, 0.5); color: #c0a6ff; }

.scope-chip.sc-position { border-color: rgba(255, 160, 0, 0.5); color: var(--color-warning); }
.scope-chip.sc-watchlist { border-color: rgba(41, 121, 255, 0.45); color: #8ab4ff; }

.signal-item.is-critical .severity-chip { border-color: rgba(255, 61, 113, 0.5); color: #ff7a9c; }
.signal-item.is-warning .severity-chip { border-color: rgba(255, 160, 0, 0.45); color: var(--color-warning); }

.unread-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-primary);
  box-shadow: 0 0 0 3px rgba(41, 121, 255, 0.16);
}

.signal-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
}

.signal-summary {
  margin: 0;
  font-size: 11px;
  line-height: 1.6;
  color: var(--text-secondary);
  word-break: break-word;
}

.signal-metrics {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.metric-chip {
  background: rgba(255, 255, 255, 0.03);
  font-family: var(--font-mono);
}

.signal-actions {
  display: flex;
  align-items: center;
}

.dense .signal-summary {
  display: none;
}

@media (max-width: 860px) {
  .signal-item {
    grid-template-columns: 3px minmax(0, 1fr);
  }

  .signal-actions {
    grid-column: 2;
    justify-content: flex-end;
  }
}
</style>
