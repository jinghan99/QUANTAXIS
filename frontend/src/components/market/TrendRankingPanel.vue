<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  getTrendRanking, type TrendBoardKind, type TrendRankingResponse,
  type TrendRankingRow,
} from '../../api/market'
import { errorMessage } from '../../shared/api/client'
import SecurityTag from '../../shared/components/SecurityTag.vue'
import StateBlock from '../../shared/components/StateBlock.vue'
import {
  formatCompact, formatDateTime, formatNumber, formatPercent, formatPrice,
} from '../../shared/utils/format'

const props = defineProps<{
  boardKind: TrendBoardKind
  board: string
}>()

const data = ref<TrendRankingResponse | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const page = ref(1)
const pageSize = ref(20)
const minScore = ref(0)
const strongOnly = ref(false)
let requestId = 0
let controller: AbortController | null = null

const rows = computed<TrendRankingRow[]>(() => data.value?.ranking.items ?? [])
const total = computed(() => data.value?.ranking.total ?? 0)
const excludedSummary = computed(() => {
  const source = data.value?.universe.excluded ?? {}
  const labels = data.value?.universe.excluded_labels ?? {}
  return Object.entries(source)
    .filter(([, count]) => count > 0)
    .sort((left, right) => right[1] - left[1])
    .map(([key, count]) => `${labels[key] || key} ${formatNumber(count, 0)}`)
    .join('、')
})
const boardLabel = computed(() => {
  const map: Record<string, string> = {
    all: '全部股票', sh: '上证A股', sz: '深证A股', bj: '京证A股',
    cyb: '创业板', kcb: '科创板',
  }
  return map[props.board] || '全部股票'
})

async function load(): Promise<void> {
  controller?.abort()
  controller = new AbortController()
  const current = ++requestId
  loading.value = true
  error.value = null
  data.value = null
  try {
    const payload = await getTrendRanking({
      board_kind: props.boardKind,
      board: props.board,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
      min_score: minScore.value,
      strong_only: strongOnly.value,
    }, controller.signal)
    if (current !== requestId) return
    data.value = payload
  } catch (cause) {
    if (current !== requestId) return
    error.value = errorMessage(cause)
  } finally {
    if (current === requestId) loading.value = false
  }
}

function retry(): void {
  void load()
}

function onPage(value: number): void {
  page.value = value
  void load()
}

function maText(row: TrendRankingRow): string {
  const parts = [
    `MA5 ${formatNumber(row.ma5, 2)}`,
    `MA10 ${formatNumber(row.ma10, 2)}`,
    `MA20 ${formatNumber(row.ma20, 2)}`,
  ]
  if (props.boardKind === 'long_60') parts.push(`MA60 ${formatNumber(row.ma60, 2)}`)
  return parts.join(' · ')
}

function maPoints(row: TrendRankingRow): string {
  const score = row.factors.ma_score
  if (score === null || score === undefined) return '—'
  return `${Math.round(score * 4)}/4`
}

function scoreWidth(row: TrendRankingRow): string {
  return `${Math.max(2, Math.min(100, Number(row.trend_score || 0)))}%`
}

watch(() => [props.boardKind, props.board, minScore.value, strongOnly.value], () => {
  page.value = 1
  void load()
})

watch(pageSize, () => {
  page.value = 1
  void load()
})

onMounted(() => { void load() })
onBeforeUnmount(() => {
  requestId += 1
  controller?.abort()
})
</script>

<template>
  <div class="trend-panel">
    <StateBlock v-if="loading && !data" state="loading" />
    <StateBlock v-else-if="error && !data" state="error" :message="error" @retry="retry" />

    <template v-else-if="data">
      <div class="trend-summary">
        <div class="summary-item">
          <span class="summary-label">数据日期</span>
          <strong class="mono">{{ data.as_of || '—' }}</strong>
        </div>
        <div class="summary-item">
          <span class="summary-label">计算时间</span>
          <span class="mono">{{ formatDateTime(data.computed_at) }}</span>
        </div>
        <div class="summary-item">
          <span class="summary-label">入池 / 评分</span>
          <span class="mono">{{ formatNumber(data.universe.scored, 0) }} / {{ formatNumber(data.universe.stock_list, 0) }}</span>
        </div>
        <div class="summary-item">
          <span class="summary-label">强趋势</span>
          <span class="mono up">{{ formatNumber(data.universe.strong, 0) }}</span>
        </div>
        <div class="summary-item">
          <span class="summary-label">范围</span>
          <span>{{ boardLabel }}</span>
        </div>
      </div>

      <el-alert v-if="data.stale" type="warning" :closable="false" show-icon
                :title="`趋势结果截至 ${data.as_of}，尚未覆盖最新交易日 ${data.latest_data_date || '—'}`"
                class="trend-alert" />
      <el-alert v-if="data.warning" type="info" :closable="false" show-icon
                :title="data.warning" class="trend-alert" />

      <div class="trend-toolbar">
        <div class="toolbar-left">
          <span class="eyebrow">筛选</span>
          <el-switch v-model="strongOnly" size="small" active-text="仅强趋势" />
          <el-select v-model="minScore" size="small" style="width: 130px">
            <el-option :value="0" label="全部分数" />
            <el-option :value="65" label="≥ 65 观察" />
            <el-option :value="70" label="≥ 70" />
            <el-option :value="75" label="≥ 75 进榜" />
          </el-select>
          <el-select v-model="pageSize" size="small" style="width: 110px">
            <el-option :value="20" label="20 条/页" />
            <el-option :value="50" label="50 条/页" />
            <el-option :value="100" label="100 条/页" />
          </el-select>
        </div>
        <span class="muted footnote">{{ data.label }} · {{ data.window }} 日窗口</span>
      </div>

      <div v-if="excludedSummary" class="excluded-line muted">
        剔除统计：{{ excludedSummary }}
      </div>

      <div class="scroll-x">
        <table class="quant-table trend-table">
          <thead>
            <tr>
              <th class="rank-col">排名</th>
              <th>证券</th>
              <th class="right">趋势分</th>
              <th>状态</th>
              <th class="right">因子 1</th>
              <th class="right">年化斜率</th>
              <th class="right">R²</th>
              <th class="right">ER</th>
              <th class="right">均线</th>
              <th class="right">收盘</th>
              <th class="right">20 日成交额</th>
              <th>标签</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.security_id">
              <td class="mono muted">{{ row.rank }}</td>
              <td><SecurityTag :security-id="row.security_id" :name="row.name" /></td>
              <td class="right">
                <div class="score-cell">
                  <span class="mono score-value">{{ formatNumber(row.trend_score, 2) }}</span>
                  <span class="score-track"><span class="score-fill" :style="{ width: scoreWidth(row) }" /></span>
                </div>
              </td>
              <td>
                <el-tag v-if="row.strong" size="small" type="danger" effect="plain">
                  {{ row.strong_entry ? '新进强趋势' : '强趋势' }}
                </el-tag>
                <span v-else class="muted">—</span>
              </td>
              <td class="right mono" :title="`斜率 ${formatNumber(row.factors.slope_annual, 4)} · R² ${formatNumber(row.factors.r2, 3)}`">
                {{ formatNumber(row.factors.f1, 3) }}
              </td>
              <td class="right mono" :class="Number(row.factors.slope_annual) >= 0 ? 'up' : 'down'">
                {{ formatPercent(row.factors.slope_annual) }}
              </td>
              <td class="right mono">{{ formatNumber(row.factors.r2, 3) }}</td>
              <td class="right mono">{{ formatNumber(row.factors.er, 3) }}</td>
              <td class="right mono" :title="maText(row)">{{ maPoints(row) }}</td>
              <td class="right mono">{{ formatPrice(row.close) }}</td>
              <td class="right mono">{{ formatCompact(row.amount20) }}</td>
              <td>
                <span class="tag-list">
                  <el-tag v-for="tag in row.tags" :key="tag" size="small" effect="plain">{{ tag }}</el-tag>
                </span>
              </td>
            </tr>
            <tr v-if="!rows.length">
              <td colspan="12" class="empty-cell muted">
                当前过滤条件下没有符合条件的股票。
                <template v-if="excludedSummary">剔除原因：{{ excludedSummary }}。</template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="trend-foot">
        <span class="muted footnote">
          共 {{ formatNumber(total, 0) }} 只；因子为当前截面百分位，趋势分为 3 日 EMA。
        </span>
        <el-pagination background size="small" layout="prev, pager, next"
                       :total="total" :page-size="pageSize" :current-page="page"
                       @current-change="onPage" />
      </div>

      <details class="methodology">
        <summary>口径与限制</summary>
        <ul>
          <li v-for="line in data.methodology" :key="line">{{ line }}</li>
        </ul>
        <p class="muted">
          本榜单只使用已采集的前复权日线和当前证券清单，不是投资建议；
          当前 ST、上市状态和股票池不是历史 PIT，不能直接用于历史回测。
        </p>
      </details>
    </template>

    <StateBlock v-else state="empty" message="暂无趋势榜数据" />
  </div>
</template>

<style scoped>
.trend-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 16px 16px;
}

.trend-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}

.summary-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 110px;
}

.summary-label {
  font-size: 10px;
  color: var(--text-muted);
}

.summary-item strong,
.summary-item span {
  font-size: 12px;
}

.trend-alert {
  margin: 0;
}

.trend-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.excluded-line {
  font-size: 11px;
  line-height: 1.6;
}

.trend-table {
  min-width: 1120px;
}

.rank-col {
  width: 52px;
}

.score-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 3px;
}

.score-value {
  font-size: 13px;
  color: var(--color-primary);
}

.score-track {
  width: 64px;
  height: 3px;
  background: var(--bg-raised);
  border-radius: 2px;
  overflow: hidden;
}

.score-fill {
  display: block;
  height: 100%;
  background: var(--color-up);
}

.tag-list {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
}

.empty-cell {
  text-align: center;
  padding: 28px 0;
}

.trend-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.footnote {
  font-size: 11px;
}

.methodology {
  font-size: 11px;
  color: var(--text-secondary);
}

.methodology summary {
  cursor: pointer;
  color: var(--text-muted);
}

.methodology ul {
  margin: 8px 0 4px;
  padding-left: 18px;
  line-height: 1.7;
}

.methodology p {
  margin: 4px 0 0;
  line-height: 1.6;
}
</style>
