<script setup lang="ts">
import { computed } from 'vue'
import { statusLabel } from '../utils/status'

const props = defineProps<{ status: string; label?: string }>()

const palette: Record<string, { label: string; type: 'primary' | 'success' | 'info' | 'warning' | 'danger' }> = {
  queued: { label: '排队中', type: 'info' },
  running: { label: '运行中', type: 'primary' },
  completed: { label: '已完成', type: 'success' },
  partial: { label: '部分完成', type: 'warning' },
  degraded: { label: '降级', type: 'warning' },
  failed: { label: '失败', type: 'danger' },
  cancelled: { label: '已取消', type: 'info' },
  stored: { label: '已存储', type: 'success' },
  available: { label: '可用', type: 'success' },
  missing: { label: '缺失', type: 'danger' },
  unsupported: { label: '不支持', type: 'warning' },
  superseded: { label: '已替代', type: 'info' },
  interrupted: { label: '已中断', type: 'danger' },
  ready: { label: '就绪', type: 'success' },
  unavailable: { label: '不可用', type: 'warning' },
  passed: { label: '校验通过', type: 'success' },
  not_run: { label: '未校验', type: 'info' },
}

const meta = computed(() => ({
  label: palette[props.status]?.label ?? statusLabel(props.status),
  type: palette[props.status]?.type ?? ('info' as const),
}))
</script>

<template>
  <el-tag :type="meta.type" size="small" effect="light" round
          :class="['status-tag', { 'is-running': status === 'running' }]">
    <span v-if="status === 'running'" class="dot live" />
    {{ label || meta.label }}
  </el-tag>
</template>

<style scoped>
.status-tag {
  font-family: var(--font-mono);
  font-size: 11px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.status-tag .dot {
  width: 6px;
  height: 6px;
}

.status-tag.is-running {
  animation: status-breathe 2.4s ease-in-out infinite;
}

.status-tag.is-running .dot {
  background: var(--color-primary);
  animation: status-dot 1.8s ease-in-out infinite;
}

@keyframes status-breathe {
  0%, 100% { box-shadow: 0 0 0 0 rgba(41, 121, 255, 0); }
  50% { box-shadow: 0 0 0 3px rgba(41, 121, 255, 0.16); }
}

@keyframes status-dot {
  0%, 100% { box-shadow: 0 0 0 0 rgba(41, 121, 255, 0.55); }
  70% { box-shadow: 0 0 0 5px rgba(41, 121, 255, 0); }
}

@media (prefers-reduced-motion: reduce) {
  .status-tag.is-running,
  .status-tag.is-running .dot {
    animation: none;
  }
}
</style>
