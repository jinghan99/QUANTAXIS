<script setup lang="ts">
import PanelCard from '../../../shared/components/PanelCard.vue'
import type { VpaHotSecurity } from '../../../api/strategies/vpa'
import { formatDate, formatNumber } from '../../../shared/utils/format'

withDefaults(defineProps<{
  items: VpaHotSecurity[]
  loading?: boolean
  error?: string | null
  activeSecurity?: string
  windowDays?: number
}>(), {
  loading: false,
  error: null,
  activeSecurity: '',
  windowDays: 90,
})

const emit = defineEmits<{ select: [securityId: string] }>()

function reasons(item: VpaHotSecurity): string[] {
  const values: string[] = []
  if (item.position_operations > 0) values.push(`持仓 ${item.position_operations} 次`)
  if (item.views > 0) values.push(`查看 ${item.views} 次`)
  if (item.latest_date) values.push(`行情 ${item.latest_date}`)
  return values
}

function activityLabel(item: VpaHotSecurity): string {
  return item.last_activity_at ? `最近 ${formatDate(item.last_activity_at)}` : '暂无活动时间'
}
</script>

<template>
  <PanelCard title="热门股票" :subtitle="`近 ${windowDays} 天持仓与查看记录 · 研究快捷入口，不是推荐`"
             :loading="loading" :error="error" :empty="!items.length"
             empty-text="暂无持仓或查看记录；加载行情后会记录查看">
    <div class="hot-list">
      <button v-for="(item, index) in items" :key="item.security_id" type="button"
              class="hot-item" :class="{ active: item.security_id === activeSecurity }"
              :title="`切换到 ${item.security_id} 继续研究`"
              @click="emit('select', item.security_id)">
        <span class="hot-rank mono" :class="{ top: index < 3 }">{{ index + 1 }}</span>
        <span class="hot-main">
          <span class="hot-identity">
            <span class="hot-code mono">{{ item.security_id }}</span>
            <span class="hot-name">{{ item.name || '名称未采集' }}</span>
          </span>
          <span class="hot-reasons muted">{{ reasons(item).join(' · ') }}</span>
        </span>
        <span class="hot-quote">
          <span class="mono">{{ formatNumber(item.latest_close, 2) }}</span>
          <span class="muted hot-activity">{{ activityLabel(item) }}</span>
        </span>
      </button>
    </div>
  </PanelCard>
</template>

<style scoped>
.hot-list {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 8px;
}

.hot-item {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  transition: border-color var(--transition), background var(--transition);
}

.hot-item:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
}

.hot-item.active {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
}

.hot-rank {
  font-size: 12px;
  color: var(--text-muted);
  text-align: center;
}

.hot-rank.top {
  color: var(--color-primary);
  font-weight: 600;
}

.hot-main {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.hot-identity {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
}

.hot-code {
  font-size: 12px;
}

.hot-name {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hot-reasons {
  font-size: 11px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hot-quote {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 3px;
  font-size: 12px;
}

.hot-activity {
  font-size: 10px;
}
</style>
