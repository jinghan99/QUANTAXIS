<script setup lang="ts">
import { computed } from 'vue'
import type { MarketBreadth, MarketIndexCard } from '../../api/market'
import { changeClass, formatNumber } from '../../shared/utils/format'

/** Compact market-wide snapshot: indices, breadth, limit moves, rating and distribution. */
const props = defineProps<{ data: MarketBreadth | null }>()

const universe = computed(() => props.data?.universe ?? null)
const indices = computed<MarketIndexCard[]>(() => props.data?.indices ?? [])
const distribution = computed(() => props.data?.distribution ?? [])

const total = computed(() => {
  const item = universe.value
  if (!item) return 0
  return item.up + item.down + item.flat
})

const distributionMax = computed(() => Math.max(1, ...distribution.value.map(item => item.count)))

const score = computed(() => props.data?.rating.score ?? 0)
const verdictTone = computed(() => score.value >= 6 ? 'up' : score.value >= 4 ? 'flat' : 'down')
const coverageLabel = computed(() => {
  const coverage = props.data?.coverage
  if (!coverage) return '—'
  return coverage.status === 'complete' ? '完整' : '部分'
})
const indexAsOf = computed(() => {
  const dates = indices.value.map(card => card.date).filter(Boolean) as string[]
  return dates.length ? dates.sort().at(-1) ?? null : null
})
const indexBehind = computed(() =>
  Boolean(indexAsOf.value && props.data?.as_of && indexAsOf.value < props.data.as_of))

function share(count: number): string {
  if (!total.value) return '0%'
  return `${(count / total.value * 100).toFixed(2)}%`
}

function barHeight(count: number): string {
  return `${Math.max(2, Math.round(count / distributionMax.value * 100))}%`
}

function bucketTone(key: string): string {
  if (key === 'limit_up' || key.startsWith('p')) return 'var(--color-up)'
  if (key === 'limit_down' || key.startsWith('m')) return 'var(--color-down)'
  return 'var(--text-muted)'
}

function pctText(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function sparkPoints(bars: Array<{ close: number }>): string {
  if (bars.length < 2) return ''
  const width = 100
  const height = 26
  const pad = 2
  const values = bars.map(bar => bar.close)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const range = max - min || 1
  return bars.map((bar, index) => {
    const x = pad + index * (width - pad * 2) / (bars.length - 1)
    const y = height - pad - (bar.close - min) / range * (height - pad * 2)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
}
</script>

<template>
  <div v-if="data" class="pulse">
    <div class="pulse-top">
      <div class="verdict" :class="verdictTone">
        <span class="eyebrow">大盘评级</span>
        <div class="verdict-score">
          <span class="metric mono">{{ formatNumber(score, 1) }}</span>
          <span class="verdict-unit">分</span>
        </div>
        <p class="verdict-advice">{{ data.rating.advice || '—' }}</p>
        <p class="verdict-inputs muted">
          <span>上涨占比 {{ formatNumber(data.rating.inputs.up_ratio * 100, 1) }}%</span>
          <span>涨停 {{ formatNumber(data.rating.inputs.limit_up, 0) }}</span>
          <span>跌停 {{ formatNumber(data.rating.inputs.limit_down, 0) }}</span>
        </p>
      </div>

      <div class="indices">
        <div v-for="card in indices" :key="card.key" class="index-card">
          <div class="index-head">
            <span class="index-label">{{ card.label }}</span>
            <span class="index-code mono">{{ card.symbol }}</span>
          </div>
          <template v-if="card.available">
            <div class="index-quote">
              <span class="mono index-close">{{ formatNumber(card.close, 2) }}</span>
              <span class="mono index-change" :class="changeClass(card.change_pct)">{{ pctText(card.change_pct) }}</span>
            </div>
            <svg class="spark" viewBox="0 0 100 26" preserveAspectRatio="none"
                 role="img" :aria-label="`${card.label} 近 ${card.bars.length} 个交易日走势`">
              <polyline :points="sparkPoints(card.bars)" fill="none" stroke-width="1.4"
                        :stroke="changeClass(card.change_pct) === 'down' ? 'var(--color-down)' : 'var(--color-up)'" />
            </svg>
            <span class="index-date mono">截至 {{ card.date }}</span>
          </template>
          <div v-else class="index-empty muted">指数数据未采集</div>
        </div>
        <div v-if="!indices.length" class="index-empty muted">指数数据未采集</div>
      </div>
    </div>

    <div class="breadth">
      <div class="breadth-head">
        <span class="eyebrow">涨跌家数</span>
        <span class="mono muted">中位数 {{ pctText(data.universe.median_change_pct) }}</span>
      </div>
      <div class="breadth-bar" role="img"
           :aria-label="`上涨 ${data.universe.up} 家，平盘 ${data.universe.flat} 家，下跌 ${data.universe.down} 家`">
        <span class="seg up" :style="{ width: share(data.universe.up) }" />
        <span class="seg flat" :style="{ width: share(data.universe.flat) }" />
        <span class="seg down" :style="{ width: share(data.universe.down) }" />
      </div>
      <div class="breadth-legend">
        <span class="up">上涨 {{ formatNumber(data.universe.up, 0) }}</span>
        <span class="flat">平盘 {{ formatNumber(data.universe.flat, 0) }}</span>
        <span class="down">下跌 {{ formatNumber(data.universe.down, 0) }}</span>
        <span class="up">涨停 {{ formatNumber(data.universe.limit_up, 0) }}</span>
        <span class="down">跌停 {{ formatNumber(data.universe.limit_down, 0) }}</span>
      </div>
    </div>

    <div class="distribution">
      <div class="distribution-head">
        <span class="eyebrow">涨跌幅分布</span>
        <span class="mono muted">
          昨日涨停今日平均
          <span :class="changeClass(data.yesterday_limit_up.average_change_pct)">
            {{ pctText(data.yesterday_limit_up.average_change_pct) }}
          </span>
          · 样本 {{ formatNumber(data.yesterday_limit_up.sample, 0) }}
        </span>
      </div>
      <div class="bars">
        <div v-for="item in distribution" :key="item.key" class="bar-column">
          <span class="bar-count mono">{{ formatNumber(item.count, 0) }}</span>
          <div class="bar-track">
            <div class="bar-fill" :style="{ height: barHeight(item.count), background: bucketTone(item.key) }" />
          </div>
          <span class="bar-label">{{ item.label }}</span>
        </div>
      </div>
      <span class="distribution-note muted">
        末档为后端分桶：涨停档含涨幅 &gt;8% 的个股，与上方涨停计数口径不同。
      </span>
    </div>

    <p class="footnote">
      数据截至 <strong class="mono">{{ data.as_of }}</strong>
      · 覆盖 <span class="mono">{{ formatNumber(data.coverage.bars, 0) }}/{{ formatNumber(data.coverage.stock_list, 0) }}</span>
      （<span class="mono">{{ formatNumber(data.coverage.ratio * 100, 1) }}%</span> · {{ coverageLabel }}）
      <span v-if="data.fallback_reason" class="warn">· {{ data.fallback_reason }}</span>
      <span v-if="indexBehind" class="muted">· 指数日线（Alpha300 历史 + TDX 增量）最新 {{ indexAsOf }}，与个股日期不同，不作同期比较</span>
      <span v-else-if="indexAsOf" class="muted">· 指数 {{ indexAsOf }}</span>
    </p>
  </div>
</template>

<style scoped>
.pulse {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.pulse-top {
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  gap: 14px;
}

.verdict {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-left-width: 3px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  min-width: 0;
}

.verdict.up { border-left-color: var(--color-up); }
.verdict.flat { border-left-color: var(--color-warning); }
.verdict.down { border-left-color: var(--color-down); }

.verdict-score {
  display: flex;
  align-items: baseline;
  gap: 4px;
  line-height: 1;
}

.verdict-score .metric {
  font-size: 30px;
  font-weight: 700;
}

.verdict.up .verdict-score .metric { color: var(--color-up); }
.verdict.flat .verdict-score .metric { color: var(--color-warning); }
.verdict.down .verdict-score .metric { color: var(--color-down); }

.verdict-unit {
  font-size: 11px;
  color: var(--text-muted);
}

.verdict-advice {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--text-primary);
  line-height: 1.4;
}

.verdict-inputs {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 10px;
  margin: 0;
  font-size: 10px;
  line-height: 1.4;
}

.verdict-inputs span {
  white-space: nowrap;
}

.indices {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  min-width: 0;
}

.index-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 9px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  min-width: 0;
}

.index-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  min-width: 0;
}

.index-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.index-code,
.index-date {
  font-size: 10px;
  color: var(--text-muted);
  white-space: nowrap;
}

.index-quote {
  display: flex;
  align-items: baseline;
  gap: 6px;
  flex-wrap: wrap;
  white-space: nowrap;
}

.index-close {
  font-size: 15px;
  font-weight: 600;
}

.index-change {
  font-size: 11px;
}

.spark {
  width: 100%;
  height: 26px;
  display: block;
}

.index-empty {
  font-size: 11px;
  padding: 6px 0;
}

.breadth {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.breadth-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
}

.breadth-bar {
  display: flex;
  width: 100%;
  height: 14px;
  border-radius: 3px;
  overflow: hidden;
  background: var(--bg-surface);
}

.seg {
  height: 100%;
  transition: width 0.25s ease;
}

.seg.up { background: var(--color-up); }
.seg.down { background: var(--color-down); }
.seg.flat { background: var(--bg-raised); }

.breadth-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-family: var(--font-mono);
  font-size: 11px;
}

.breadth-legend span {
  white-space: nowrap;
}

.distribution {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.distribution-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 11px;
}

.bars {
  display: flex;
  align-items: flex-end;
  gap: 5px;
}

.bar-column {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
}

.bar-count {
  font-size: 9px;
  color: var(--text-secondary);
  line-height: 1;
}

.bar-track {
  width: 100%;
  max-width: 30px;
  height: 44px;
  display: flex;
  align-items: flex-end;
}

.bar-fill {
  width: 100%;
  border-radius: 2px 2px 0 0;
  min-height: 2px;
  opacity: 0.9;
  transition: height 0.25s ease;
}

.bar-label {
  font-size: 9px;
  color: var(--text-muted);
  white-space: nowrap;
}

.distribution-note {
  font-size: 10px;
  line-height: 1.4;
}

.footnote {
  margin: 0;
  padding-top: 10px;
  border-top: 1px solid var(--border-color);
  font-size: 10px;
  color: var(--text-secondary);
  line-height: 1.5;
}

.footnote .warn {
  color: var(--color-warning);
}

@media (max-width: 1500px) {
  .indices {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 1200px) {
  .pulse-top {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 640px) {
  .indices {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
