<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'
import type { IconId } from '../../app/navigation'

const props = withDefaults(defineProps<{
  label: string
  value: string
  hint?: string
  tone?: 'default' | 'primary' | 'up' | 'down' | 'warning' | 'info'
  icon?: IconId
  loading?: boolean
}>(), { tone: 'default', loading: false })

// 长文本（日期、状态、口径）自动降一档字号并允许换行，避免省略号吃掉关键信息。
const sizeClass = computed(() => {
  const length = (props.value ?? '').length
  if (length > 10) return 'is-long'
  if (length > 7) return 'is-medium'
  return ''
})
</script>

<template>
  <div class="stat-card" :class="`tone-${tone}`">
    <div class="stat-head">
      <span class="stat-label">{{ label }}</span>
      <span v-if="icon" class="stat-icon"><AppIcon :name="icon" :size="16" /></span>
    </div>
    <el-skeleton v-if="loading" :rows="0" animated class="stat-skeleton">
      <template #template><el-skeleton-item variant="h1" style="width: 70%; height: 26px" /></template>
    </el-skeleton>
    <div v-else class="metric metric-xl stat-value" :class="sizeClass"
         :title="value">{{ value }}</div>
    <p v-if="hint" class="stat-hint" :title="hint">{{ hint }}</p>
  </div>
</template>

<style scoped>
.stat-card {
  position: relative;
  background: var(--bg-panel);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  padding: 14px 16px 14px;
  box-shadow: var(--shadow-panel);
  overflow: hidden;
  min-width: 0;
}

.stat-card::after {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 2px;
  background: var(--border-strong);
}

.stat-card.tone-primary::after { background: var(--color-primary); }
.stat-card.tone-up::after { background: var(--color-up); }
.stat-card.tone-down::after { background: var(--color-down); }
.stat-card.tone-warning::after { background: var(--color-warning); }
.stat-card.tone-info::after { background: var(--color-info); }

.stat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.stat-label {
  font-size: 11px;
  letter-spacing: 1.1px;
  text-transform: uppercase;
  color: var(--text-secondary);
}

.stat-icon {
  color: var(--text-muted);
}

.stat-value {
  margin-top: 8px;
  color: var(--text-primary);
  font-size: 26px;
  line-height: 1.2;
  overflow-wrap: anywhere;
}

/* 日期 10 字符、状态与口径名称较长时降字号，保证整串可见 */
.stat-value.is-medium { font-size: 20px; }
.stat-value.is-long { font-size: 16px; }

.stat-skeleton {
  margin-top: 10px;
}

.stat-hint {
  margin: 4px 0 0;
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
