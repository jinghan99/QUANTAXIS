<script setup lang="ts">
/** M5：全市场缠论信号榜（概率降序；默认 10 条，可展开）。 */
import { computed, ref } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import type { ChanRank, ChanRankItem } from '../../../api/strategies/chan'
import { formatNumber, formatPercent, formatPrice } from '../../../shared/utils/format'

const props = withDefaults(defineProps<{
  rank: ChanRank | null
  loading?: boolean
  error?: string | null
  expanded?: boolean
  scope?: number
}>(), { loading: false, error: null, expanded: false })

const emit = defineEmits<{ more: []; retry: []; select: [securityId: string]; scope: [value: number | undefined] }>()

const TYPE_LABEL: Record<string, string> = { B1: '一买', B2: '二买', B3: '三买' }

const activeBoard = ref<'buy' | 'watch'>('buy')
const sideFilter = ref<'all' | 'right'>('all')

const filteredItems = computed(() => {
  const items = props.rank?.items ?? []
  return sideFilter.value === 'right'
    ? items.filter((item) => item.trade_side === 'right')
    : items
})

const boardItems = computed(() =>
  filteredItems.value.filter((item) => (item.board ?? 'watch') === activeBoard.value),
)

const counts = computed(() => {
  const items = filteredItems.value
  const fromMeta = (props.rank?.meta as Record<string, unknown> | undefined)?.boards as
    | Record<string, number>
    | undefined
  // 页签计数以“本次返回的列表”为准，避免与 limit 截断后的行数不一致
  return {
    buy: items.filter((i) => i.board === 'buy').length,
    watch: items.filter((i) => i.board === 'watch').length,
  }
})

function items(): ChanRankItem[] {
  const list = boardItems.value
  return props.expanded ? list : list.slice(0, 10)
}

function warmingText(): string {
  if (props.rank?.meta?.cache === 'warming') {
    const progress = (props.rank?.meta as Record<string, any> | undefined)?.progress
    if (progress && progress.total) {
      return `全市场扫描计算中 ${progress.done}/${progress.total}，稍后自动刷新`
    }
    return '全市场扫描计算中，稍后自动刷新'
  }
  return '最近窗口内没有确认买点（不是行情无数据）'
}

function subtitle(): string {
  const meta = props.rank?.meta
  if (!meta) return '全市场 · 质量分数降序'
  const cache = meta.cache === 'hit'
    ? '缓存'
    : meta.cache === 'disk'
      ? '当日缓存'
      : meta.cache === 'warming'
        ? '计算中'
        : '已计算'
  const scopeLabel = props.scope ? `前 ${props.scope} 只` : '全市场'
  const minute = meta.minute_data === 'available'
    ? `60 分钟 ${meta.minute_symbols ?? 0} 只`
    : '60 分钟不可用'
  return `${meta.as_of || '—'} · ${scopeLabel} · 覆盖 ${meta.covered}/${meta.universe} · ${meta.horizon} 日 · ${cache} · ${minute}`
}

const GRADE_CLASS: Record<string, string> = {
  'S+': 'grade-splus', S: 'grade-s', A: 'grade-a', B: 'grade-b', C: 'grade-c', D: 'grade-d',
}

function gradeText(item: ChanRankItem): string {
  return item.grade_v2 ? `${item.grade_v2}` : '—'
}

function modelText(item: ChanRankItem): string {
  const labels: Record<string, string> = { B1: '一买·左', B2: '二买·右', B3: '三买·右', T4: '趋势·右' }
  return labels[String(item.model || '')] || String(item.model || item.signal_type)
}

function pct(value: number | null | undefined): string {
  return value == null ? '—' : formatPercent(value)
}

function trendText(item: ChanRankItem): string {
  const parts = [`60日 ${pct(item.ret60)}`]
  if (item.vs_ma60 != null) parts.push(`MA60 ${pct(item.vs_ma60)}`)
  if (item.from_high120 != null) parts.push(`距高 ${pct(item.from_high120)}`)
  return parts.join(' · ')
}

function sideText(item: ChanRankItem): string {
  return item.trade_side === 'right' ? '右侧' : '左侧'
}

function probText(item: ChanRankItem): string {
  return item.up_probability == null ? '—' : formatPercent(item.up_probability)
}

function edgeText(item: ChanRankItem): string {
  return item.edge == null ? '—' : formatPercent(item.edge)
}

function tagId(securityId: string): string {
  return securityId.replace(/^(SH|SZ|BJ)/, '$1:')
}

function basisLabel(basis: string): string {
  return ({ full_bucket: '同结构', signal_type: '同类型', base_rate: '基准' } as Record<string, string>)[basis] || basis
}
</script>

<template>
  <PanelCard class="rank-card" title="信号榜（综合评分）"
             :subtitle="subtitle()" :loading="loading"
             :error="error" :empty="!loading && !error && !items().length && rank?.meta?.cache !== 'warming'"
             :empty-text="warmingText()">
    <template #extra>
      <span class="rank-actions">
        <el-select :model-value="scope ?? 0" size="small" style="width: 104px"
                   @update:model-value="(v: any) => emit('scope', v === 0 ? undefined : v)">
          <el-option label="全市场" :value="0" />
          <el-option label="前 1000 只" :value="1000" />
          <el-option label="前 300 只" :value="300" />
        </el-select>
        <el-button link size="small" @click="emit('retry')">刷新</el-button>
        <el-button link size="small" @click="emit('more')">{{ expanded ? '收起' : '展开更多' }}</el-button>
      </span>
    </template>
    <div class="rank-filter">
      <el-radio-group :model-value="sideFilter" size="small"
                      @update:model-value="(v: any) => (sideFilter = v)">
        <el-radio-button value="all" label="all">全部</el-radio-button>
        <el-radio-button value="right" label="right">仅右侧</el-radio-button>
      </el-radio-group>
      <span class="muted">右侧 = B2/B3/趋势延续；左侧 = B1</span>
    </div>
    <div class="rank-tabs">
      <button type="button" class="rank-tab" :class="{ active: activeBoard === 'buy' }"
              @click="activeBoard = 'buy'">买入榜 {{ counts.buy }}</button>
      <button type="button" class="rank-tab" :class="{ active: activeBoard === 'watch' }"
              @click="activeBoard = 'watch'">观察榜 {{ counts.watch }}</button>
    </div>
    <div class="rank-list">
      <button v-for="(item, index) in items()" :key="item.security_id + item.confirmed_on"
              type="button" class="rank-item" @click="emit('select', item.security_id)">
        <span class="rank-no mono">{{ index + 1 }}</span>
        <span class="rank-main">
          <span class="rank-title">
            <SecurityTag :security-id="tagId(item.security_id)" :name="item.name" />
            <span class="rank-grade" :class="GRADE_CLASS[String(item.grade_v2 || 'D')]">
              {{ gradeText(item) }}
            </span>
            <span class="tag">{{ modelText(item) }}</span>
            <span class="tag side" :class="item.trade_side === 'right' ? 'side-right' : 'side-left'">
              {{ sideText(item) }}
            </span>
            <span class="muted mono">{{ item.confirmed_on }}</span>
          </span>
          <span class="rank-meta muted">
            评分 {{ item.score ?? '—' }} · {{ trendText(item) }} · {{ item.completeness != null ? `完整度 ${Math.round(item.completeness * 100)}%` : '' }}
            · 上涨 {{ probText(item) }} · 样本 {{ item.sample_size }}
          </span>
          <span v-if="item.hard_filter && !item.hard_filter.passed" class="rank-warn">
            结构过滤：{{ item.hard_filter.reasons.join('；') }}
          </span>
        </span>
      </button>
    </div>
    <p class="rank-note muted">
      按《评分系统 V2.0》质量分排序（S+≥90 / S≥85 / A≥75 / B≥65 / C≥50 / D&lt;50）；
      同分按 60 日动量降序。上涨概率为样本内历史频率，不构成收益承诺。
    </p>
  </PanelCard>
</template>

<style scoped>
.rank-tabs { display: flex; gap: 8px; margin-bottom: 8px; }
.rank-tab { flex: 1; padding: 4px 8px; border-radius: 6px; cursor: pointer;
  background: transparent; border: 1px solid var(--border, rgba(148,163,184,.25));
  color: var(--text-muted); font-size: 12px; }
.rank-tab.active { color: var(--text-primary, #f5f7fa); border-color: var(--primary, #409eff);
  background: rgba(64,158,255,.12); }
.rank-list { display: flex; flex-direction: column; gap: 6px; }
.rank-item { display: flex; gap: 8px; text-align: left; padding: 6px 8px; border-radius: 6px;
  border: 1px solid transparent; background: transparent; cursor: pointer; }
.rank-item:hover { background: rgba(148, 163, 184, 0.12); }
.rank-no { width: 20px; color: var(--text-muted); }
.rank-main { display: flex; flex-direction: column; gap: 2px; }
.rank-title { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; }
.rank-title > * { white-space: nowrap; }
.tag { font-size: 12px; color: var(--danger, #ff7875); }
.rank-meta { font-size: 12px; }
.rank-actions { display: inline-flex; gap: 6px; }
.rank-note { margin: 8px 0 0; font-size: 12px; }
.rank-filter { display: flex; gap: 8px; align-items: center; margin-bottom: 8px; font-size: 12px; }
.rank-grade { font-size: 12px; font-weight: 700; padding: 0 6px; border-radius: 4px; }
.grade-splus { color: #ffd166; background: rgba(255, 209, 102, .14); }
.grade-s { color: #ffb020; background: rgba(255, 176, 32, .14); }
.grade-a { color: #52e5a6; background: rgba(82, 229, 166, .14); }
.grade-b { color: #5aa9e6; background: rgba(90, 169, 230, .14); }
.grade-c { color: #b8c4d0; background: rgba(184, 196, 208, .12); }
.grade-d { color: #8b98a5; background: rgba(139, 152, 165, .10); }
.tag.side-right { color: #52e5a6; }
.tag.side-left { color: #ffb020; }
.rank-warn { font-size: 12px; color: var(--danger, #ff7875); }
</style>
