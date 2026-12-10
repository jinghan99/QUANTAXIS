<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatCard from '../../shared/components/StatCard.vue'
import BoardMemberTable from '../../components/market/BoardMemberTable.vue'
import BoardFlowHistory from '../../components/market/BoardFlowHistory.vue'
import type { BoardMembersResponse } from '../../api/market'
import {
  formatCompact, formatNumber, formatRatioPercent,
} from '../../shared/utils/format'

const route = useRoute()
const router = useRouter()
const payload = ref<BoardMembersResponse | null>(null)

const boardCode = computed(() => String(route.params.boardCode ?? ''))
const asOf = computed(() => typeof route.query.date === 'string' ? route.query.date : '')

const board = computed(() => payload.value?.board ?? null)
const snapshot = computed(() => payload.value?.snapshot ?? null)
const freshness = computed(() => snapshot.value?.freshness ?? null)
const typeLabel = computed(() => board.value?.board_type === 'concept' ? '概念板块' : '行业板块')
const qualityLabels: Record<string, string> = {
  ok: '正常', partial: '部分', degraded: '降级', failed: '失败', unavailable: '不可用',
}
const dateOptions = computed(() => snapshot.value?.dates ?? [])

watch([boardCode, asOf], () => {
  payload.value = null
})

function quality(value: string | null | undefined): string {
  if (!value) return '—'
  return qualityLabels[value] ?? value
}

function pctText(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function money(value: number | null | undefined): string {
  return value === null || value === undefined ? '—' : formatCompact(value)
}

function onLoaded(value: BoardMembersResponse): void {
  payload.value = value
}

function setDate(value: string): void {
  void router.replace({
    name: 'market-board',
    params: { boardCode: boardCode.value },
    query: value ? { date: value } : {},
  })
}
</script>

<template>
  <div class="page board-detail">
    <div class="detail-head">
      <div class="head-main">
        <el-button size="small" text @click="router.push({ name: 'market-boards' })">← 返回板块列表</el-button>
        <div class="title-row">
          <h1>{{ board?.board_name || '板块详情' }}</h1>
          <span class="type-tag" :class="board?.board_type">{{ typeLabel }}</span>
          <span class="mono muted">{{ board?.board_code || boardCode }}</span>
        </div>
        <p class="muted">
          <template v-if="snapshot">
            快照日 <strong class="mono">{{ snapshot.as_of_date }}</strong>
            · 采集于 {{ snapshot.observed_at || '—' }}
            <template v-if="snapshot.is_latest"> · 最新已采集快照</template>
          </template>
          <template v-else>成分股、资金流与节点信息</template>
        </p>
      </div>
      <div class="head-actions">
        <el-select :model-value="asOf" size="small" style="width: 150px"
                   placeholder="最新快照" @change="setDate">
          <el-option value="" label="最新快照" />
          <el-option v-for="item in dateOptions" :key="item" :value="item" :label="item" />
        </el-select>
      </div>
    </div>

    <el-alert v-if="freshness && !freshness.is_fresh" type="warning" :closable="false" show-icon
              :title="`数据滞后：应有 ${freshness.expected_as_of} 的板块快照，当前为 ${snapshot?.as_of_date}；采集任务可能尚未完成。`" />
    <el-alert v-else-if="snapshot && !snapshot.is_latest" type="info" :closable="false" show-icon
              :title="`这是历史快照，最新已采集日为 ${snapshot.latest_as_of_date}。`" />

    <section class="stat-grid">
      <StatCard label="板块涨跌幅" :value="pctText(board?.pct_change)" tone="up" icon="chart" />
      <StatCard label="主力净流入" :value="money(board?.net_inflow)"
                :hint="board?.flow_status === 'available' ? '新浪板块口径' : '资金流未采集'" icon="chart" />
      <StatCard label="净流入占比" :value="pctText(board?.net_inflow_ratio_pct)" icon="chart" />
      <StatCard label="成交额" :value="money(board?.amount)" icon="chart" />
      <StatCard label="资金流评分" :value="formatNumber(board?.flow_score, 1)"
                hint="25–75，公式封顶" icon="chart" />
      <StatCard label="成分股" :value="formatNumber(board?.member_count, 0)"
                :hint="board?.members_status === 'available' ? '当日成员快照' : '成员未采集'" icon="chart" />
    </section>

    <BoardFlowHistory :board-code="boardCode" />

    <PanelCard title="节点信息" subtitle="板块身份、采集快照与来源质量（只读）" compact-state>
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item label="板块 ID">{{ board?.board_id || '—' }}</el-descriptions-item>
        <el-descriptions-item label="板块代码">{{ board?.board_code || '—' }}</el-descriptions-item>
        <el-descriptions-item label="板块类型">{{ typeLabel }}</el-descriptions-item>
        <el-descriptions-item label="数据来源">{{ board?.source || '—' }}</el-descriptions-item>
        <el-descriptions-item label="成员快照日">{{ snapshot?.as_of_date || '—' }}</el-descriptions-item>
        <el-descriptions-item label="采集时刻">{{ snapshot?.observed_at || '—' }}</el-descriptions-item>
        <el-descriptions-item label="成员质量">{{ quality(board?.members_source_quality) }}</el-descriptions-item>
        <el-descriptions-item label="快照运行">{{ snapshot?.run_id || '—' }}</el-descriptions-item>
        <el-descriptions-item label="资金流来源">{{ board?.provider || '—' }}</el-descriptions-item>
        <el-descriptions-item label="资金流质量">{{ quality(snapshot?.flow_source_quality ?? board?.source_quality) }}</el-descriptions-item>
        <el-descriptions-item label="资金流交易日">
          {{ board?.trade_date || (board?.trade_date_source === 'not_reported' ? '来源未提供（按快照日）' : '—') }}
        </el-descriptions-item>
        <el-descriptions-item label="资金流覆盖率">{{ formatRatioPercent(board?.coverage_ratio, 1) }}</el-descriptions-item>
        <el-descriptions-item label="资金流运行">{{ snapshot?.flow_run_id || '—' }}</el-descriptions-item>
        <el-descriptions-item label="资金流快照日">{{ snapshot?.flow_as_of_date || '—' }}</el-descriptions-item>
        <el-descriptions-item label="数据新鲜度">
          <span v-if="freshness" :class="freshness.is_fresh ? 'up' : 'down'">
            {{ freshness.is_fresh ? '已到位' : `滞后（应为 ${freshness.expected_as_of}）` }}
          </span>
          <span v-else class="muted">交易日历不可用</span>
        </el-descriptions-item>
        <el-descriptions-item label="采集计划">{{ freshness?.schedule || '工作日 16:20' }}</el-descriptions-item>
      </el-descriptions>
    </PanelCard>

    <PanelCard title="成分股" :subtitle="`${board?.board_name || boardCode} · ${snapshot?.as_of_date || '最新快照'}`" flush>
      <BoardMemberTable :board-code="boardCode" :as-of="asOf" @loaded="onLoaded" />
    </PanelCard>
  </div>
</template>

<style scoped>
.board-detail {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-main {
  flex: 1;
  min-width: 260px;
}

.title-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}

.title-row h1 {
  margin: 4px 0;
  font-size: 24px;
  letter-spacing: 0.02em;
}

.head-main p {
  margin: 0;
  font-size: 12px;
}

.head-actions {
  display: flex;
  gap: var(--space-2);
  align-items: center;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: var(--space-3);
}

.type-tag {
  padding: 1px 8px;
  border-radius: 10px;
  font-size: 11px;
  border: 1px solid var(--border-color);
  color: var(--text-secondary);
}

.type-tag.industry {
  color: var(--color-info);
  border-color: var(--color-info);
}

.type-tag.concept {
  color: var(--color-warning);
  border-color: var(--color-warning);
}

.up {
  color: var(--color-up);
}

.down {
  color: var(--color-down);
}

@media (max-width: 1200px) {
  .stat-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 860px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
