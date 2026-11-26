<script setup lang="ts">
import StateBlock from './StateBlock.vue'

withDefaults(defineProps<{
  title: string
  subtitle?: string
  loading?: boolean
  error?: string | null
  empty?: boolean
  emptyText?: string
  flush?: boolean
  compactState?: boolean
}>(), {
  subtitle: '',
  loading: false,
  error: null,
  empty: false,
  emptyText: '暂无数据',
  flush: false,
  compactState: false,
})

const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <section class="inner-panel">
    <header class="inner-head">
      <div class="inner-title">
        <h3 class="panel-title">{{ title }}</h3>
        <span v-if="subtitle" class="inner-subtitle">{{ subtitle }}</span>
      </div>
      <div class="inner-extra"><slot name="extra" /></div>
    </header>
    <div class="inner-body" :class="{ flush }">
      <StateBlock
        :state="loading ? 'loading' : error ? 'error' : empty ? 'empty' : 'ready'"
        :message="error || emptyText" :compact="compactState" @retry="emit('retry')"
      >
        <slot />
      </StateBlock>
    </div>
  </section>
</template>

<style scoped>
.inner-panel {
  display: flex;
  flex-direction: column;
  background: var(--bg-panel);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-panel);
  min-width: 0;
  transition: border-color var(--transition);
}

.inner-panel:hover {
  border-color: var(--border-strong);
}

.inner-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 13px 16px;
  border-bottom: 1px solid var(--border-color);
  flex-wrap: wrap;
}

.inner-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
}

.inner-subtitle {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
}

.inner-extra {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.inner-body {
  padding: 16px;
  min-width: 0;
}

.inner-body.flush {
  padding: 0;
}

@media (max-width: 640px) {
  .inner-body {
    padding: 12px;
  }

  .inner-subtitle {
    display: none;
  }
}
</style>
