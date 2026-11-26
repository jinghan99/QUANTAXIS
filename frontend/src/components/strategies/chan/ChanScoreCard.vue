<script setup lang="ts">
/** 单股质量分卡片（V2.0）：等级、总分、分项与硬性过滤。 */
import { computed } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import type { ChanScore, ChanScoreCandidate } from '../../../api/strategies/chan'
import { formatPercent, formatPrice } from '../../../shared/utils/format'

const emit = defineEmits<{ retry: []; backfill: [] }>()

const props = withDefaults(defineProps<{
  score: ChanScore | null
  loading?: boolean
  error?: string | null
  security?: string
  backfilling?: boolean
}>(), { loading: false, error: null, security: '', backfilling: false })

const PART_LABELS: Record<string, string> = {
  trend: '趋势结构',
  macd: 'MACD 背驰',
  structure: '结构完整性',
  multi_timeframe: '多周期位置',
  volume: '量能',
  risk_reward: '风险收益比',
  parent: '前期一买',
  impulse: '首次上涨',
  pullback: '回调结构',
  confirm: '买点确认',
  zone: '中枢识别',
  breakout: '突破力度',
}

const MODEL_LABELS: Record<string, string> = {
  B1: '一买（左侧）', B2: '二买（右侧）', B3: '三买（右侧）', T4: '趋势延续（辅助）',
}

const GRADE_CLASS: Record<string, string> = {
  'S+': 'grade-splus', S: 'grade-s', A: 'grade-a', B: 'grade-b', C: 'grade-c', D: 'grade-d',
}

const primary = computed(() => props.score?.primary ?? null)
const parts = computed(() => {
  const value = primary.value
  if (!value) return []
  return Object.entries(value.parts).map(([key, part]) => ({
    key,
    label: PART_LABELS[key] || key,
    score: part.score,
    max: part.max,
    status: part.status,
    ratio: part.max > 0 ? Math.max(0, Math.min(1, part.score / part.max)) : 0,
  }))
})

const subtitle = computed(() => {
  const meta = props.score?.meta
  if (!meta) return props.security || ''
  return `${meta.as_of || '—'} · ${meta.basis === 'xd' ? '线段中枢' : '笔中枢'} · 60 分钟${meta.minute_data === 'available' ? '已计入' : '缺失'}`
})

function modelText(model: string): string {
  return MODEL_LABELS[model] || model
}

function pct(value: number | null | undefined): string {
  return value == null ? '—' : formatPercent(value)
}

function trendOf(item: ChanScoreCandidate | null) {
  return item?.trend ?? props.score?.meta.trend ?? {
    ret20: null, ret60: null, vs_ma60: null, from_high120: null,
  }
}

function statusHint(key: string, status: string): string {
  if (status === 'missing') return '缺数据'
  if (status === 'unavailable') return key === 'risk_reward' ? '无有效目标位' : '不适用'
  return ''
}
</script>

<template>
  <PanelCard class="score-card" title="质量分（V2.0）" :subtitle="subtitle" :loading="loading" :error="error"
             :empty="!loading && !error && (score?.status === 'empty' || score?.status === 'stale')"
             :empty-text="score?.status === 'stale'
               ? '当前没有有效买点：最近候选已失效或过期，历史记录见事件表'
               : '当前没有已确认的买点或趋势延续候选，无法评分'">
    <template #extra>
      <span class="score-actions">
        <el-button size="small" :loading="backfilling" @click="emit('backfill')">补齐数据</el-button>
        <span v-if="primary" class="grade-badge" :class="GRADE_CLASS[String(primary.grade || 'D')]">
          {{ primary.grade || '—' }}
        </span>
      </span>
    </template>

    <template v-if="primary">
      <div class="score-head">
        <div class="score-value" :class="GRADE_CLASS[String(primary.grade || 'D')]">{{ primary.score }}</div>
        <div class="score-meta">
          <span class="tag">{{ modelText(primary.model) }}</span>
          <span class="tag" :class="primary.side === 'right' ? 'side-right' : 'side-left'">
            {{ primary.side === 'right' ? '右侧' : '左侧' }}
          </span>
          <span v-if="primary.signal_status === 'invalidated' || primary.signal_status === 'expired'"
                class="tag invalidated">
            {{ primary.signal_status === 'invalidated' ? '已失效' : '已过期' }}
          </span>
          <span class="muted mono">{{ primary.confirmed_on }}</span>
          <span v-if="primary.scored_as_of" class="muted">按 {{ primary.scored_as_of }} 重算</span>
        </div>
        <div class="score-sub muted">
          完整度 {{ Math.round((primary.completeness ?? 0) * 100) }}% ·
          盈亏比 {{ primary.risk_reward == null ? '—' : primary.risk_reward }} ·
          触发 {{ formatPrice(primary.price_trigger) }} · 失效 {{ formatPrice(primary.price_invalidate) }}
        </div>
      </div>

      <ul class="score-parts">
        <li v-for="part in parts" :key="part.key" class="score-part">
          <span class="part-label">{{ part.label }}</span>
          <span class="part-bar"><i :style="{ width: `${part.ratio * 100}%` }" /></span>
          <span class="part-value mono">
            {{ part.score }}<template v-if="statusHint(part.key, part.status)">（{{ statusHint(part.key, part.status) }}）</template>
            <span class="muted">/{{ part.max }}</span>
          </span>
        </li>
      </ul>

      <p v-if="primary.signal_status === 'invalidated'" class="score-warn">
        该信号已失效：收盘价已跌破失效价，仅作历史记录，不得当作当前买点。
      </p>
      <p v-else-if="primary.signal_status === 'expired'" class="score-warn">
        该信号已过期：确认后超过有效根数仍未触发，仅作历史记录，不得当作当前买点。
      </p>
      <p v-if="primary.hard_filter && !primary.hard_filter.passed" class="score-warn">
        结构过滤：{{ primary.hard_filter.reasons.join('；') }}
      </p>

      <div class="score-trend muted">
        60 日 {{ pct(trendOf(primary).ret60) }} · MA60 {{ pct(trendOf(primary).vs_ma60) }} ·
        距 120 日高 {{ pct(trendOf(primary).from_high120) }}
      </div>

      <div v-if="score?.alternatives?.length" class="score-alts muted">
        其他候选：
        <span v-for="alt in score.alternatives" :key="alt.signal_type" class="alt">
          {{ alt.signal_type }} {{ alt.score }}（{{ alt.grade || '—' }}{{ alt.filtered ? '，结构过滤' : '' }}{{
            alt.signal_status === 'expired' ? '，已过期'
              : alt.signal_status === 'invalidated' ? '，已失效' : ''
          }}）
        </span>
      </div>

      <p v-if="(primary.completeness ?? 1) < 0.999" class="score-note muted">
        缺项提示：当前完整度 {{ Math.round((primary.completeness ?? 0) * 100) }}%，
        评级按可得分数计算，相对偏保守。
      </p>
      <p class="score-note muted">
        分数按 V2.0 权重计算，不代表胜率；指标按信号确认日重算，60 分钟缺失时对应分项不加分。
      </p>
    </template>
  </PanelCard>
</template>

<style scoped>
.score-card { min-width: 0; }
.score-actions { display: inline-flex; gap: 8px; align-items: center; }
.grade-badge { font-size: 12px; font-weight: 700; padding: 1px 8px; border-radius: 4px; }
.grade-splus { color: #ffd166; background: rgba(255, 209, 102, .14); }
.grade-s { color: #ffb020; background: rgba(255, 176, 32, .14); }
.grade-a { color: #52e5a6; background: rgba(82, 229, 166, .14); }
.grade-b { color: #5aa9e6; background: rgba(90, 169, 230, .14); }
.grade-c { color: #b8c4d0; background: rgba(184, 196, 208, .12); }
.grade-d { color: #8b98a5; background: rgba(139, 152, 165, .10); }
.score-head { display: flex; flex-direction: column; gap: 4px; margin-bottom: 8px; }
.score-value { font-size: 30px; font-weight: 700; line-height: 1.1; }
.score-meta { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; }
.score-sub { font-size: 12px; }
.tag { font-size: 12px; }
.side-right { color: #52e5a6; }
.side-left { color: #ffb020; }
.invalidated { color: var(--danger, #ff7875); }
.score-parts { list-style: none; margin: 0 0 8px; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.score-part { display: grid; grid-template-columns: 92px 1fr 74px; gap: 8px; align-items: center; font-size: 12px; }
.part-bar { height: 6px; border-radius: 3px; background: rgba(148, 163, 184, .18); overflow: hidden; }
.part-bar i { display: block; height: 100%; background: var(--primary, #409eff); }
.part-value { text-align: right; }
.score-warn { margin: 0 0 6px; font-size: 12px; color: var(--danger, #ff7875); }
.score-trend { font-size: 12px; margin-bottom: 4px; }
.score-alts { font-size: 12px; margin-bottom: 4px; }
.alt { margin-right: 8px; }
.score-note { margin: 6px 0 0; font-size: 12px; }
</style>
