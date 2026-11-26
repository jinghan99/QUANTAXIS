<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import type { IconId } from '../../app/navigation'

withDefaults(defineProps<{
  label: string
  value: string
  hint?: string
  tone?: 'default' | 'primary' | 'up' | 'down' | 'warning' | 'info'
  icon?: IconId
  loading?: boolean
}>(), { tone: 'default', loading: false })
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
    <div v-else class="metric metric-xl stat-value">{{ value }}</div>
    <p v-if="hint" class="stat-hint">{{ hint }}</p>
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
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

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
