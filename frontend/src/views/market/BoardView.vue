<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatCard from '../../shared/components/StatCard.vue'
import StateBlock from '../../shared/components/StateBlock.vue'
import {
  getBoards, type BoardListResponse, type BoardRow, type BoardSortField,
  type BoardTypeFilter,
} from '../../api/market'
import { useAsync } from '../../shared/composables/useAsync'
import { changeClass, formatCompact, formatNumber } from '../../shared/utils/format'

const route = useRoute()
const router = useRouter()

const BOARD_SORTS: BoardSortField[] = [
  'net_inflow', 'pct_change', 'amount', 'score', 'members', 'streak', 'name',
]
const pageSize = 20

const typeOptions: Array<{ value: BoardTypeFilter; label: string }> = [
  { value: 'all', label: '全部板块' },
  { value: 'industry', label: '行业板块' },
  { value: 'concept', label: '概念板块' },
]
const sortLabels: Record<BoardSortField, string> = {
  net_inflow: '净流入',
  pct_change: '涨跌幅',
  amount: '成交额',
  score: '资金流评分',
  members: '成分股数',
  streak: '连续净流入',
  name: '名称',
}

function parseType(value: unknown): BoardTypeFilter {
  return value === 'industry' || value === 'concept' ? value : 'all'
}

function parseSort(value: unknown): BoardSortField {
  return BOARD_SORTS.includes(value as BoardSortField)
    ? value as BoardSortField : 'net_inflow'
}

const boardType = computed(() => parseType(route.query.type))
const asOf = computed(() => typeof route.query.date === 'string' ? route.query.date : '')
const sort = computed(() => parseSort(route.query.sort))
const order = computed<'asc' | 'desc'>(() => route.query.order === 'asc' ? 'asc' : 'desc')
const page = computed(() => {
  const value = Number(route.query.page)
  return Number.isInteger(value) && value > 0 ? value : 1
})
const hasFlow = computed(() => route.query.flow === '1')
const hasMembers = computed(() => route.query.members === '1')
const appliedQuery = computed(() => String(route.query.q ?? ''))
const searchDraft = ref(appliedQuery.value)

watch(appliedQuery, value => { searchDraft.value = value })

const board = useAsync<BoardListResponse>(signal => getBoards({
  boardType: boardType.value,
  asOfDate: asOf.value,
  query: appliedQuery.value,
  sort: sort.value,
  order: order.value,
  limit: pageSize,
  offset: (page.value - 1) * pageSize,
  hasFlow: hasFlow.value,
  hasMembers: hasMembers.value,
}, signal))

const data = computed(() => board.data.value)
const rows = computed(() => data.value?.items ?? [])
const total = computed(() => data.value?.total ?? 0)
const stats = computed(() => data.value?.snapshot.stats)
const freshness = computed(() => data.value?.snapshot.freshness ?? null)
const stale = computed(() => !!freshness.value && !freshness.value.is_fresh)
const historical = computed(() => !!data.value && !data.value.snapshot.is_latest)
const viewState = computed<'loading' | 'error' | 'empty' | 'ready'>(() => {
  if (board.loading.value && !data.value) return 'loading'
  if (board.error.value && !data.value) return 'error'
  if (!data.value || !data.value.items.length) return 'empty'
  return 'ready'
})
const stateMessage = computed(() => {
  if (viewState.value === 'error') return board.error.value ?? '板块数据加载失败'
  if (viewState.value === 'empty') return '所选条件暂无板块数据'
  return ''
})
const flowPartial = computed(() =>
  data.value?.snapshot.flow_source_quality === 'partial'
  || data.value?.snapshot.flow_source_quality === 'degraded')

const dateOptions = computed(() => [
  { value: '', label: '最新快照' },
  ...(data.value?.dates ?? []).map(value => ({ value, label: value })),
])

function updateQuery(patch: Record<string, string | undefined>): void {
  const merged: Record<string, string> = {}
  for (const [key, value] of Object.entries(route.query)) {
    if (typeof value === 'string' && value) merged[key] = value
  }
  for (const [key, value] of Object.entries(patch)) {
    if (value === undefined || value === '') delete merged[key]
    else merged[key] = value
  }
  if (merged.type === 'all') delete merged.type
  if (merged.sort === 'net_inflow') delete merged.sort
  if (merged.order === 'desc') delete merged.order
  if (merged.page === '1') delete merged.page
  void router.replace({ name: 'market-boards', query: merged })
}

function reload(): void {
  void board.run()
}

function onSearch(): void {
  updateQuery({ q: searchDraft.value.trim() || undefined, page: undefined })
}

function setType(value: BoardTypeFilter): void {
  updateQuery({ type: value === 'all' ? undefined : value, page: undefined })
}

function setDate(value: string): void {
  updateQuery({ date: value || undefined, page: undefined })
}

function toggleFlow(): void {
  updateQuery({ flow: hasFlow.value ? undefined : '1', page: undefined })
}

function toggleMembers(): void {
  updateQuery({ members: hasMembers.value ? undefined : '1', page: undefined })
}

function toggleSort(field: BoardSortField): void {
  if (sort.value === field) {
    updateQuery({
      sort: field === 'net_inflow' ? undefined : field,
      order: order.value === 'desc' ? 'asc' : undefined,
      page: undefined,
    })
    return
  }
  updateQuery({
    sort: field === 'net_inflow' ? undefined : field,
    order: field === 'name' ? 'asc' : undefined,
    page: undefined,
  })
}

function sortLabel(field: BoardSortField): string {
  if (sort.value !== field) return ''
  return order.value === 'desc' ? ' ↓' : ' ↑'
}

function pctText(value: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function money(value: number | null): string {
  return value === null || value === undefined ? '—' : formatCompact(value)
}

function openBoard(row: BoardRow): void {
  void router.push({
    name: 'market-board',
    params: { boardCode: row.board_code },
    query: asOf.value ? { date: asOf.value } : {},
  })
}

function onPage(value: number): void {
  updateQuery({ page: value > 1 ? String(value) : undefined })
}

watch(() => route.query, () => { void board.run() }, { deep: true })
onMounted(reload)
</script>

<template>
  <div class="page board-view">
    <div class="board-head">
      <div class="head-accent" />
      <div class="head-main">
        <span class="eyebrow">SECTOR &amp; CONCEPT BOARDS</span>
        <h1>板块行情</h1>
        <p class="muted">
          <template v-if="data">
            行业与概念板块 · 数据截至 <strong class="mono">{{ data.as_of_date }}</strong>
            · 采集于 {{ data.observed_at || '—' }}
            · 资金流可用 {{ formatNumber(data.snapshot.with_flow, 0) }}/{{ formatNumber(data.snapshot.defined_boards, 0) }}
          </template>
          <template v-else>行业/概念板块列表、资金流排行与成分股</template>
        </p>
      </div>
      <div class="head-actions">
        <el-select :model-value="asOf" size="small" style="width: 150px"
                   placeholder="最新快照" @change="setDate">
          <el-option v-for="item in dateOptions" :key="item.value || 'latest'"
                     :value="item.value" :label="item.label" />
        </el-select>
        <el-button size="small" type="primary" :loading="board.loading.value" @click="reload">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="stale" type="warning" :closable="false" show-icon
              :title="`数据滞后：应有 ${freshness?.expected_as_of} 的板块快照，当前为 ${data?.as_of_date}；16:20 采集任务可能尚未完成。`" />
    <el-alert v-else-if="historical" type="info" :closable="false" show-icon
              :title="`这是历史快照，最新已采集日为 ${data?.snapshot.latest_as_of_date}。`" />
    <el-alert v-if="flowPartial" type="warning" :closable="false" show-icon
              title="板块资金流采集质量为 partial：新浪未提供交易日，资金流以采集快照日为准，不是交易所主力资金真值。" />
    <el-alert v-if="board.error.value && data" type="error" :closable="false" show-icon
              :title="`刷新失败：${board.error.value}`" />

    <section class="stat-grid">
      <StatCard label="板块总数" :value="formatNumber(data?.snapshot.defined_boards, 0)"
                :hint="`行业 ${data?.snapshot.industry_boards ?? '—'} · 概念 ${data?.snapshot.concept_boards ?? '—'}`"
                icon="chart" :loading="board.loading.value && !data" />
      <StatCard label="上涨板块" :value="formatNumber(stats?.advancing, 0)"
                :hint="`下跌 ${stats?.declining ?? '—'} · 平盘 ${stats?.flat ?? '—'}`"
                tone="up" icon="chart" :loading="board.loading.value && !data" />
      <StatCard label="资金流可用" :value="formatNumber(data?.snapshot.with_flow, 0)"
                :hint="`无资金流 ${stats?.without_flow ?? '—'} 个`"
                tone="info" icon="chart" :loading="board.loading.value && !data" />
      <StatCard label="成员可用" :value="formatNumber(data?.snapshot.with_members, 0)"
                :hint="`无成员快照 ${stats?.without_members ?? '—'} 个`"
                icon="chart" :loading="board.loading.value && !data" />
    </section>

    <PanelCard title="板块资金流排行" flush
               :subtitle="data ? `${formatNumber(total, 0)} 个板块 · ${data.as_of_date}` : '行业 / 概念板块'">
      <template #extra>
        <span v-if="board.loading.value" class="muted">加载中…</span>
        <span v-else class="muted mono">按{{ sortLabels[sort] }}排序{{ order === 'desc' ? ' ↓' : ' ↑' }}</span>
      </template>

      <div class="board-tabs">
        <button v-for="item in typeOptions" :key="item.value" type="button"
                class="board-tab" :class="{ active: boardType === item.value }"
                @click="setType(item.value)">{{ item.label }}</button>
        <span class="tab-divider" />
        <button type="button" class="filter-chip" :class="{ active: hasFlow }"
                @click="toggleFlow">仅有资金流</button>
        <button type="button" class="filter-chip" :class="{ active: hasMembers }"
                @click="toggleMembers">仅有成分股</button>
      </div>

      <div class="board-toolbar">
        <el-input v-model="searchDraft" size="small" clearable placeholder="搜索板块名称或代码"
                  style="width: 240px" @keyup.enter="onSearch" @clear="onSearch" />
        <el-button size="small" @click="onSearch">搜索</el-button>
        <span class="muted">点击板块行查看节点信息与成分股</span>
      </div>

      <StateBlock :state="viewState" :message="stateMessage" @retry="reload">
        <div class="scroll-x">
          <table class="quant-table board-table">
            <thead>
              <tr>
                <th class="rank-col">#</th>
                <th>板块名称</th>
                <th>类型</th>
                <th class="right sortable" @click="toggleSort('pct_change')">涨跌幅{{ sortLabel('pct_change') }}</th>
                <th class="right sortable" @click="toggleSort('net_inflow')">主力净流入{{ sortLabel('net_inflow') }}</th>
                <th class="right">净流入占比</th>
                <th class="right sortable" @click="toggleSort('amount')">成交额{{ sortLabel('amount') }}</th>
                <th class="right sortable" @click="toggleSort('score')">资金流评分{{ sortLabel('score') }}</th>
                <th class="right sortable" @click="toggleSort('streak')">连续净流入{{ sortLabel('streak') }}</th>
                <th class="right sortable" @click="toggleSort('members')">成分股{{ sortLabel('members') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, index) in rows" :key="row.board_id" class="board-row"
                  @click="openBoard(row)">
                <td class="mono muted">{{ data ? (data.offset + index + 1) : index + 1 }}</td>
                <td class="name-cell">
                  <div>{{ row.board_name }}</div>
                  <div class="board-code mono muted">{{ row.board_code }}</div>
                </td>
                <td>
                  <span class="type-tag" :class="row.board_type">
                    {{ row.board_type === 'industry' ? '行业' : '概念' }}
                  </span>
                </td>
                <td class="mono right" :class="changeClass(row.pct_change)">{{ pctText(row.pct_change) }}</td>
                <td class="mono right" :class="changeClass(row.net_inflow)">{{ money(row.net_inflow) }}</td>
                <td class="mono right">{{ pctText(row.net_inflow_ratio_pct) }}</td>
                <td class="mono right">{{ money(row.amount) }}</td>
                <td class="mono right">{{ formatNumber(row.flow_score, 1) }}</td>
                <td class="mono right" :class="(row.streak ?? 0) > 0 ? 'up' : ''">
                  {{ row.streak === null ? '—' : `${row.streak} 天` }}
                </td>
                <td class="mono right">
                  <template v-if="row.members_status === 'available'">{{ formatNumber(row.member_count, 0) }}</template>
                  <span v-else class="muted">未采集</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="table-foot">
          <ul class="notes">
            <li v-for="note in data?.notes ?? []" :key="note">{{ note }}</li>
          </ul>
          <el-pagination background size="small" layout="prev, pager, next"
                         :current-page="page" :page-size="pageSize" :total="total"
                         @current-change="onPage" />
        </div>
      </StateBlock>
    </PanelCard>
  </div>
</template>

<style scoped>
.board-view {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.board-head {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-accent {
  width: 4px;
  height: 46px;
  border-radius: 2px;
  background: var(--color-info);
}

.head-main {
  flex: 1;
  min-width: 240px;
}

.head-main h1 {
  margin: 2px 0 4px;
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
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}

.board-tabs {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
  align-items: center;
  padding: 10px 16px;
  border-bottom: 1px solid var(--border-color);
}

.board-tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: all var(--transition);
}

.board-tab:hover {
  color: var(--text-primary);
  background: var(--bg-surface);
}

.board-tab.active {
  color: var(--color-info);
  border-color: var(--color-info);
  background: var(--color-info-soft);
}

.tab-divider {
  width: 1px;
  height: 18px;
  background: var(--border-color);
  margin: 0 4px;
}

.filter-chip {
  border: 1px dashed var(--border-color);
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  padding: 5px 10px;
  border-radius: 12px;
  cursor: pointer;
}

.filter-chip.active {
  color: var(--color-primary);
  border-color: var(--color-primary);
  border-style: solid;
  background: var(--color-primary-soft);
}

.board-toolbar {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 10px 16px;
  flex-wrap: wrap;
}

.board-table th.sortable {
  cursor: pointer;
  user-select: none;
}

.board-table th.sortable:hover {
  color: var(--color-primary);
}

.rank-col {
  width: 48px;
}

.right {
  text-align: right;
}

.board-row {
  cursor: pointer;
}

.name-cell {
  color: var(--text-primary);
}

.board-code {
  font-size: 10px;
  line-height: 1.4;
}

.type-tag {
  display: inline-block;
  padding: 1px 7px;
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

.table-foot {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 16px;
  border-top: 1px solid var(--border-color);
}

.notes {
  margin: 0;
  padding-left: 16px;
  font-size: 11px;
  color: var(--text-muted);
  line-height: 1.7;
}

@media (max-width: 1200px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 860px) {
  .stat-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
