<script setup lang="ts">
/**
 * 热门股票（与 VPA 共用同一口径：近 90 天持仓与查看记录）。
 *
 * 数据来自 VPA 的公开 API `/vpa/api/hot`（跨模块只走 api 函数，不引用其组件）。
 * VPA 未启用或不可用时显示明确错误，不用空表冒充"没有热门"。
 */
import PanelCard from '../../../shared/components/PanelCard.vue'
import type { VpaHotSecurity } from '../../../api/strategies/vpa'
import { formatNumber } from '../../../shared/utils/format'

const props = withDefaults(defineProps<{
  items: VpaHotSecurity[]
  loading?: boolean
  error?: string | null
  activeSecurity?: string
  windowDays?: number
  limit?: number
}>(), { loading: false, error: null, activeSecurity: '', windowDays: 90, limit: 6 })

const emit = defineEmits<{ select: [securityId: string]; more: []; refresh: [] }>()

function visible(): VpaHotSecurity[] {
  return (props.items || []).slice(0, props.limit)
}

function idOf(item: VpaHotSecurity): string {
  return String(item.security_id || '').replace(':', '')
}

function reasons(item: VpaHotSecurity): string {
  const parts: string[] = []
  if (item.position_operations > 0) parts.push(`持仓 ${item.position_operations} 次`)
  if (item.views > 0) parts.push(`查看 ${item.views} 次`)
  if (item.latest_date) parts.push(`行情 ${item.latest_date}`)
  return parts.join(' · ')
}
</script>

<template>
  <PanelCard class="hot-card" title="热门股票"
             :subtitle="`近 ${windowDays} 天持仓与查看记录 · 研究快捷入口，不是推荐`"
             :loading="loading" :error="error"
             :empty="!loading && !error && visible().length === 0"
             empty-text="暂无持仓或查看记录">
    <template #extra>
      <span class="hot-actions">
        <el-button link size="small" @click="emit('refresh')">刷新</el-button>
        <el-button link size="small" @click="emit('more')">更多</el-button>
      </span>
    </template>

    <div class="hot-list">
      <button v-for="(item, index) in visible()" :key="item.security_id" type="button"
              class="hot-item" :class="{ active: idOf(item) === activeSecurity }"
              :title="`切换到 ${idOf(item)} 绘制缠论`"
              @click="emit('select', idOf(item))">
        <span class="hot-rank mono" :class="{ top: index < 3 }">{{ index + 1 }}</span>
        <span class="hot-main">
          <span class="hot-identity">
            <span class="hot-code mono">{{ idOf(item) }}</span>
            <span class="hot-name">{{ item.name || '名称未采集' }}</span>
          </span>
          <span class="hot-reasons muted">{{ reasons(item) || '暂无活动' }}</span>
        </span>
        <span class="hot-quote">
          <span class="mono">{{ item.latest_close == null ? '—' : formatNumber(item.latest_close, 2) }}</span>
          <span class="muted hot-activity">{{ item.last_activity_at ? item.last_activity_at.slice(0, 10) : '—' }}</span>
        </span>
      </button>
    </div>
  </PanelCard>
</template>

<style scoped>
.hot-card :deep(.inner-head) { flex-wrap: wrap; row-gap: 2px; }
.hot-card :deep(.inner-title) { min-width: 118px; flex: 1 1 auto; white-space: nowrap; }
.hot-card :deep(.inner-title h3) { white-space: nowrap; }
.hot-card :deep(.inner-subtitle) { white-space: normal; line-height: 1.35; }
.hot-actions { display: inline-flex; gap: 4px; flex: 0 0 auto; }
.hot-list { display: flex; flex-direction: column; gap: 4px; }
.hot-item {
  display: grid; grid-template-columns: 22px 1fr auto; gap: 8px; align-items: center;
  padding: 6px 8px; border: 1px solid transparent; border-radius: 6px;
  background: var(--bg-elevated, #1b2430); color: inherit; text-align: left; cursor: pointer;
}
.hot-item:hover { border-color: var(--border-strong, #2c3a4a); }
.hot-item.active { border-color: var(--primary, #4b8bf5); }
.hot-rank { color: var(--text-muted, #8b98a5); font-size: 12px; }
.hot-rank.top { color: var(--warning, #f0b429); font-weight: 600; }
.hot-main { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.hot-identity { display: flex; gap: 8px; align-items: baseline; }
.hot-code { font-size: 12px; }
.hot-name { font-size: 13px; }
.hot-reasons { font-size: 11px; }
.hot-quote { display: flex; flex-direction: column; align-items: flex-end; gap: 2px; font-size: 12px; }
.hot-activity { font-size: 11px; }
.muted { color: var(--text-muted, #8b98a5); }
</style>
