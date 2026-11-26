<script setup lang="ts">
withDefaults(defineProps<{
  state: 'loading' | 'error' | 'empty' | 'ready'
  message?: string
  compact?: boolean
}>(), { message: '', compact: false })
const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="state !== 'ready'" class="state-block" :class="{ compact }">
    <template v-if="state === 'loading'">
      <el-skeleton :rows="compact ? 2 : 4" animated />
    </template>
    <template v-else-if="state === 'error'">
      <el-alert type="error" :closable="false" show-icon :title="message || '数据加载失败'">
        <template #default>
          <el-button size="small" text type="primary" @click="emit('retry')">重试</el-button>
        </template>
      </el-alert>
    </template>
    <template v-else>
      <el-empty :description="message || '暂无数据'" :image-size="compact ? 48 : 72" />
    </template>
  </div>
  <slot v-else />
</template>

<style scoped>
.state-block {
  display: grid;
  place-items: center;
  padding: 8px 0;
  min-height: 120px;
}

.state-block.compact {
  min-height: 60px;
  padding: 0;
}

.state-block :deep(.el-empty) {
  padding: 6px 0;
}

.state-block :deep(.el-empty__description p) {
  color: var(--text-muted);
  font-size: 12px;
}
</style>
