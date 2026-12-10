<script setup lang="ts">
import { computed, onMounted, watch } from 'vue'
import PanelCard from '../../shared/components/PanelCard.vue'
import { getSecurityBoards, type SecurityBoardsResponse } from '../../api/market'
import { useAsync } from '../../shared/composables/useAsync'
import { formatCompact, formatNumber } from '../../shared/utils/format'

const props = defineProps<{ security: string; asOf?: string }>()

const boards = useAsync<SecurityBoardsResponse>(signal => getSecurityBoards({
  security: props.security,
  asOfDate: props.asOf ?? '',
}, signal))

const data = computed(() => boards.data.value)
const industry = computed(() => data.value?.industry ?? [])
const concept = computed(() => data.value?.concept ?? [])
const empty = computed(() => !!data.value && !data.value.total)
const subtitle = computed(() => data.value
  ? `快照 ${data.value.as_of_date} · 行业 ${industry.value.length} · 概念 ${concept.value.length}`
  : '个股已采集的行业与概念归属')

function reload(): void {
  void boards.run()
}

onMounted(reload)
watch(() => [props.security, props.asOf], reload)
</script>

<template>
  <PanelCard title="所属板块" :subtitle="subtitle"
             :loading="boards.loading.value && !data"
             :error="boards.error.value && !data ? boards.error.value : null"
             :empty="empty" empty-text="该证券暂无已采集板块归属" @retry="reload">
    <template #extra>
      <span v-if="data" class="muted mono">{{ data.security_id }}</span>
    </template>

    <div v-if="!empty" class="board-groups">
      <section v-if="industry.length" class="board-group">
        <div class="group-title">行业板块</div>
        <div class="board-list">
          <router-link v-for="item in industry" :key="item.board_id" class="board-item"
                       :to="{ name: 'market-board', params: { boardCode: item.board_code }, query: asOf ? { date: asOf } : {} }">
            <span class="board-name">{{ item.board_name }}</span>
            <span class="mono muted">成分 {{ formatNumber(item.member_count, 0) }}</span>
            <span class="mono" :class="(item.net_inflow ?? 0) >= 0 ? 'up' : 'down'">
              {{ formatCompact(item.net_inflow) }}
            </span>
          </router-link>
        </div>
      </section>

      <section v-if="concept.length" class="board-group">
        <div class="group-title">概念板块 <span class="muted">按净流入排序</span></div>
        <div class="board-list">
          <router-link v-for="item in concept" :key="item.board_id" class="board-item"
                       :to="{ name: 'market-board', params: { boardCode: item.board_code }, query: asOf ? { date: asOf } : {} }">
            <span class="board-name">{{ item.board_name }}</span>
            <span class="mono muted">评分 {{ formatNumber(item.flow_score, 1) }}</span>
            <span class="mono" :class="(item.net_inflow ?? 0) >= 0 ? 'up' : 'down'">
              {{ formatCompact(item.net_inflow) }}
            </span>
          </router-link>
        </div>
      </section>
    </div>

    <ul v-if="data?.notes.length" class="board-notes">
      <li v-for="note in data.notes" :key="note">{{ note }}</li>
    </ul>
  </PanelCard>
</template>

<style scoped>
.board-groups {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.group-title {
  font-size: 12px;
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.board-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.board-item {
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  padding: 4px 10px;
  border: 1px solid var(--border-color);
  border-radius: 14px;
  background: var(--bg-surface);
  font-size: 12px;
  color: var(--text-primary);
  text-decoration: none;
}

.board-item:hover {
  border-color: var(--color-info);
}

.board-name {
  font-weight: 500;
}

.board-item .mono {
  font-size: 11px;
}

.up {
  color: var(--color-up);
}

.down {
  color: var(--color-down);
}

.board-notes {
  margin: var(--space-2) 0 0;
  padding-left: 16px;
  font-size: 11px;
  color: var(--text-muted);
  line-height: 1.7;
}
</style>
