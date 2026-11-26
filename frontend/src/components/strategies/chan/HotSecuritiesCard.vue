<script setup lang="ts">
/** 缠论信号榜（服务端按成交额解析股票池 + 最近买点排序）。 */
import PanelCard from '../../../shared/components/PanelCard.vue'
import type { ChanHot, ChanHotItem } from '../../../api/strategies/chan'
import { formatNumber } from '../../../shared/utils/format'

const props = withDefaults(defineProps<{
  hot: ChanHot | null
  loading?: boolean
  error?: string | null
  activeSecurity?: string
  limit?: number
}>(), { loading: false, error: null, activeSecurity: '', limit: 6 })

const emit = defineEmits<{ select: [securityId: string]; more: []; refresh: [] }>()

const TYPE_LABEL: Record<string, string> = { B1: '一买', B2: '二买', B3: '三买' }

function items(): ChanHotItem[] {
  return (props.hot?.items || []).slice(0, props.limit)
}

function subtitle(): string {
  const meta = props.hot?.meta
  if (!meta) return '结构信号 · 研究入口'
  return `${meta.as_of || '—'} · 前 ${meta.scope.requested} 只 · ${meta.window} bar 内`
}
</script>

<template>
  <PanelCard class="hot-card" title="缠论信号榜" :subtitle="subtitle()" :loading="loading" :error="error"
             :empty="!loading && !error && items().length === 0"
             empty-text="最近窗口内没有确认的买点（不是行情无数据）">
    <template #extra>
      <span class="hot-actions">
        <el-button link size="small" @click="emit('refresh')">刷新</el-button>
        <el-button link size="small" @click="emit('more')">更多</el-button>
      </span>
    </template>
    <div class="hot-list">
      <button v-for="(item, index) in items()" :key="item.security_id" type="button"
              class="hot-item" :class="{ active: item.security_id === activeSecurity }"
              :title="`切换到 ${item.security_id} 绘制四个级别`"
              @click="emit('select', item.security_id)">
        <span class="hot-rank mono" :class="{ top: index < 3 }">{{ index + 1 }}</span>
        <span class="hot-main">
          <span class="hot-identity">
            <span class="hot-code mono">{{ item.security_id }}</span>
            <span class="hot-name">{{ item.name || '名称未采集' }}</span>
          </span>
          <span class="hot-reasons muted">
            {{ TYPE_LABEL[item.signal_type] || item.signal_type }} · 强度
            {{ item.strength.toFixed(2) }} · 确认 {{ item.dt_confirm.slice(0, 10) }}
          </span>
        </span>
        <span class="hot-quote">
          <span class="mono">{{ formatNumber(item.last_close, 2) }}</span>
          <span class="muted hot-activity">{{ item.bars }} 根</span>
        </span>
      </button>
    </div>
    <p v-if="hot?.meta.state === 'degraded'" class="warn-note">
      部分标的加载失败（{{ hot.meta.failed }}）：
      {{ (hot.meta.failures || []).slice(0, 3).join('；') }}
    </p>
  </PanelCard>
</template>

<style scoped>
/* 窄栏下标题/副标题不得被操作按钮挤成竖排 */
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
.warn-note { margin: 6px 0 0; color: var(--warning, #f0b429); font-size: 12px; }
</style>
