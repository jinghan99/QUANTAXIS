<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import SecurityTag from '../../shared/components/SecurityTag.vue'
import StateBlock from '../../shared/components/StateBlock.vue'
import {
  getBoardMembers, type BoardMemberRow, type BoardMembersResponse,
} from '../../api/market'
import { errorMessage } from '../../shared/api/client'
import { changeClass, formatCompact, formatNumber } from '../../shared/utils/format'

type MemberSort = 'code' | 'change_pct' | 'close' | 'amount'

const props = withDefaults(defineProps<{
  boardId?: string
  boardCode?: string
  asOf?: string
  showIndustry?: boolean
}>(), {
  boardId: '',
  boardCode: '',
  asOf: '',
  showIndustry: true,
})
const emit = defineEmits<{ loaded: [BoardMembersResponse] }>()

const rows = ref<BoardMemberRow[]>([])
const total = ref(0)
const loading = ref(false)
const error = ref<string | null>(null)
const notes = ref<string[]>([])
const query = ref('')
const page = ref(1)
const pageSize = 20
const sort = ref<MemberSort>('code')
const order = ref<'asc' | 'desc'>('asc')
const snapshotDate = ref('')
let controller: AbortController | null = null

const sortLabels: Record<MemberSort, string> = {
  code: '代码', close: '收盘', change_pct: '涨跌幅', amount: '成交额',
}

const state = computed<'loading' | 'error' | 'empty' | 'ready'>(() => {
  if (loading.value) return 'loading'
  if (error.value) return 'error'
  if (!rows.value.length) return 'empty'
  return 'ready'
})
const stateMessage = computed(() => {
  if (error.value) return error.value
  if (!rows.value.length) return notes.value[0] ?? '该板块在所选日期没有成员快照'
  return ''
})

function pctText(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function sortLabel(field: MemberSort): string {
  return sort.value === field ? (order.value === 'desc' ? ' ↓' : ' ↑') : ''
}

async function load(): Promise<void> {
  if (!props.boardId && !props.boardCode) return
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = null
  try {
    const payload = await getBoardMembers({
      boardId: props.boardId || undefined,
      boardCode: props.boardCode || undefined,
      asOfDate: props.asOf,
      query: query.value.trim(),
      limit: pageSize,
      offset: (page.value - 1) * pageSize,
      sort: sort.value,
      order: order.value,
    }, controller.signal)
    rows.value = payload.items
    total.value = payload.total
    notes.value = payload.notes
    snapshotDate.value = payload.snapshot?.as_of_date ?? ''
    emit('loaded', payload)
  } catch (cause) {
    if (controller.signal.aborted) return
    error.value = errorMessage(cause)
  } finally {
    if (controller && !controller.signal.aborted) loading.value = false
  }
}

function onSearch(): void {
  page.value = 1
  void load()
}

function toggleSort(field: MemberSort): void {
  if (sort.value === field) {
    order.value = order.value === 'desc' ? 'asc' : 'desc'
  } else {
    sort.value = field
    order.value = field === 'code' ? 'asc' : 'desc'
  }
  page.value = 1
  void load()
}

function onPage(value: number): void {
  page.value = value
  void load()
}

watch(() => [props.boardId, props.boardCode, props.asOf], () => {
  page.value = 1
  query.value = ''
  rows.value = []
  void load()
})
onMounted(load)

defineExpose({ reload: load })
</script>

<template>
  <div class="member-table-wrap">
    <div class="member-toolbar">
      <el-input v-model="query" size="small" clearable placeholder="搜索代码或名称"
                style="width: 220px" @keyup.enter="onSearch" @clear="onSearch" />
      <el-button size="small" @click="onSearch">搜索</el-button>
      <span class="muted">共 {{ formatNumber(total, 0) }} 只</span>
      <span v-if="loading" class="muted">加载中…</span>
    </div>

    <StateBlock :state="state" :message="stateMessage" @retry="load">
      <div class="scroll-x">
        <table class="quant-table member-table">
          <thead>
            <tr>
              <th class="sortable" @click="toggleSort('code')">证券{{ sortLabel('code') }}</th>
              <th>名称</th>
              <th v-if="showIndustry">所属行业</th>
              <th class="right sortable" @click="toggleSort('close')">最新收盘（不复权）{{ sortLabel('close') }}</th>
              <th class="right sortable" @click="toggleSort('change_pct')">涨跌幅{{ sortLabel('change_pct') }}</th>
              <th class="right sortable" @click="toggleSort('amount')">成交额{{ sortLabel('amount') }}</th>
              <th>数据日期</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.security_id">
              <td><SecurityTag :security-id="row.security_id" :name="row.name" /></td>
              <td class="name-cell">
                {{ row.name || '名称未采集' }}
                <span v-if="row.quote?.suspended" class="suspend-tag">停牌</span>
              </td>
              <td v-if="showIndustry" class="industry-cell">
                <router-link v-if="row.industry" class="industry-link"
                             :to="{ name: 'market-board', params: { boardCode: row.industry.board_id.split(':').pop() }, query: snapshotDate ? { date: snapshotDate } : {} }">
                  {{ row.industry.board_name }}
                </router-link>
                <span v-else class="muted">未采集</span>
              </td>
              <td class="mono right">{{ formatNumber(row.quote?.close, 2) }}</td>
              <td class="mono right" :class="changeClass(row.quote?.change_pct)">
                {{ pctText(row.quote?.change_pct) }}
              </td>
              <td class="mono right">{{ row.quote?.amount == null ? '—' : formatCompact(row.quote.amount) }}</td>
              <td class="mono muted">{{ row.quote?.date || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </StateBlock>

    <div class="member-foot">
      <ul class="notes">
        <li v-for="note in notes" :key="note">{{ note }}</li>
      </ul>
      <el-pagination v-if="total > pageSize" background size="small" layout="prev, pager, next"
                     :current-page="page" :page-size="pageSize" :total="total"
                     @current-change="onPage" />
    </div>
    <p class="muted footnote">
      行情为不复权日线；排序按{{ sortLabels[sort] }}{{ order === 'desc' ? '降序' : '升序' }}，无行情的证券排在最后。
    </p>
  </div>
</template>

<style scoped>
.member-table-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.member-toolbar {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.member-table th.sortable {
  cursor: pointer;
  user-select: none;
}

.member-table th.sortable:hover {
  color: var(--color-primary);
}

.right {
  text-align: right;
}

.name-cell,
.industry-cell {
  white-space: nowrap;
}

.industry-link {
  color: var(--color-info);
}

.suspend-tag {
  margin-left: 6px;
  padding: 0 5px;
  border: 1px solid var(--border-color);
  border-radius: 3px;
  font-size: 10px;
  color: var(--text-muted);
}

.member-foot {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.notes {
  margin: 0;
  padding-left: 16px;
  font-size: 11px;
  color: var(--text-muted);
  line-height: 1.7;
}

.footnote {
  margin: 0;
  font-size: 11px;
}
</style>
