<script setup lang="ts">
/**
 * 三评分体系卡片：Chan 40% / VPA 35%（Supply/Demand 各 50%）/ Trend 25%。
 *
 * 分数与状态分开展示；门控优先于综合分；缺失项显示原因，不补分。
 */
import { computed } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import StateBlock from '../../../shared/components/StateBlock.vue'
import { formatNumber } from '../../../shared/utils/format'
import type {
  ChanVpaScoreModule, ChanVpaScoreSystem,
} from '../../../api/strategies/chanvpa'

const props = withDefaults(defineProps<{
  score: ChanVpaScoreSystem | null | undefined
  loading?: boolean
}>(), { loading: false })

const moduleLabels: Record<string, string> = {
  chan: '缠论结构',
  vpa: 'VPA 供需',
  trend: '趋势确认',
}
const partLabels: Record<string, string> = {
  structure_level: '走势结构与级别',
  bi_zs: '笔与中枢结构',
  divergence: '背驰质量',
  buy_type: '买点类型与质量',
  risk: '结构破坏与风险',
  volume_decay: '下跌成交量衰减',
  range_contraction: '下跌波幅收缩',
  efficiency_decay: '下跌推进效率',
  support_test: '支撑测试质量',
  volume_expansion: '上涨成交量扩张',
  price_performance: '上涨价格表现',
  close_strength: '收盘位置与拒绝下跌',
  breakout: '需求推动的结构突破',
  ma_structure: '均线结构',
  slope: '趋势斜率与方向',
  momentum: '趋势动能',
  swing_structure: '高低点结构',
}

const statusMeta = computed(() => {
  const status = props.score?.status
  if (status === 'insufficient') return { status: 'unavailable', label: '不可评估' }
  if (status === 'partial') return { status: 'degraded', label: '部分可评估' }
  return { status: 'available', label: '可评估' }
})

const credibility = computed(() => {
  const level = props.score?.credibility.level
  if (level === 'high') return { status: 'available', label: '可信度高' }
  if (level === 'medium') return { status: 'degraded', label: '可信度中' }
  return { status: 'unavailable', label: '可信度低' }
})

const modules = computed(() => {
  const modules = props.score?.modules
  if (!modules) return []
  return [modules.chan, modules.vpa, modules.trend]
})

const subParts = (module: ChanVpaScoreModule | undefined): Array<[string, { score: number; max: number; status: string }]> => {
  if (!module) return []
  // VPA 的 supply/demand 已在上方单独展示，不在明细里重复。
  return Object.entries(module.parts ?? {}).filter(([key]) => key !== 'supply' && key !== 'demand')
}

const vpaModule = computed(() => props.score?.modules.vpa)
const supplyBand = computed(() => (vpaModule.value?.parts?.supply as { band?: string })?.band ?? '—')
const demandBand = computed(() => (vpaModule.value?.parts?.demand as { band?: string })?.band ?? '—')
const phaseChange = computed(() => props.score?.phase_change ?? null)
const directionLabel = computed(() => {
  const direction = phaseChange.value?.direction
  if (direction === 'advance') return '前进'
  if (direction === 'regress') return '回退'
  if (direction === 'stay') return '持平'
  return '无历史'
})
const percent = (score: number): number => Math.max(0, Math.min(100, Math.round(score)))
</script>

<template>
  <PanelCard title="三评分体系" subtitle="Chan 40% · VPA 35%（Supply / Demand 各 50%）· Trend 25% · 门控优先">
    <StateBlock v-if="loading" state="loading" />
    <template v-else-if="score">
      <div class="summary-row">
        <StatusTag :status="statusMeta.status" :label="statusMeta.label" />
        <StatusTag :status="credibility.status" :label="credibility.label" />
        <span class="summary-text">
          门控：<strong>{{ score.gates.label }}</strong>
          <template v-if="score.gates.phase_label"> · 阶段 {{ score.gates.phase }} {{ score.gates.phase_label }}</template>
        </span>
        <span class="summary-text">买点 {{ score.buy.type ?? '无' }}（{{ score.buy.status }}）</span>
        <span v-if="phaseChange?.previous_as_of" class="summary-text">
          阶段变化：{{ phaseChange.previous_phase }} → {{ phaseChange.current_phase }}
          （{{ directionLabel }}，上一日 {{ phaseChange.previous_as_of }}）
        </span>
      </div>

      <div class="advice" :class="`tone-${score.advice.tone}`">
        <div class="advice-main">
          <p class="advice-label">
            {{ score.advice.label }}
            <span class="hint">· {{ score.advice.composite_band ?? '不可评估' }}</span>
          </p>
          <p class="advice-action">{{ score.advice.action }}</p>
          <p class="hint">{{ score.advice.summary }}</p>
        </div>
        <div class="advice-score">
          <span class="mono advice-value">{{ score.composite === null ? '—' : formatNumber(score.composite, 1) }}</span>
          <span class="hint">总分 / 100</span>
        </div>
      </div>

      <div class="module-grid">
        <section v-for="(module, index) in modules" :key="moduleLabels[['chan','vpa','trend'][index]]" class="module-card">
          <header>
            <h4>{{ moduleLabels[['chan','vpa','trend'][index]] }}</h4>
            <span class="module-score mono">{{ formatNumber(module.score, 1) }} / {{ module.max }}</span>
          </header>
          <el-progress :percentage="percent(module.score)" :stroke-width="6" :show-text="false" />
          <p class="hint">
            {{ module.band ?? '—' }} · 可计算率 {{ formatNumber(module.completeness * 100, 0) }}%
          </p>
          <template v-if="index === 1">
            <div class="vpa-split">
              <div>
                <p class="split-title">Supply Exhaustion（50%）</p>
                <p class="mono">{{ formatNumber(module.supply?.score, 1) }} · {{ supplyBand }}</p>
              </div>
              <div>
                <p class="split-title">Demand Entry（50%）</p>
                <p class="mono">{{ formatNumber(module.demand?.score, 1) }} · {{ demandBand }}</p>
              </div>
            </div>
          </template>
          <ul class="part-list">
            <li v-for="[key, part] in subParts(module)" :key="key">
              <span>{{ partLabels[key] ?? key }}</span>
              <span class="mono" :class="{ muted: part.status !== 'available' }">
                {{ formatNumber(part.score, 1) }}/{{ part.max }}
                <template v-if="part.status !== 'available'">（{{ part.status }}）</template>
              </span>
            </li>
          </ul>
        </section>
      </div>

      <div class="detail-grid">
        <div>
          <p class="detail-title">门控未满足</p>
          <ul v-if="score.gates.unmet.length" class="bullet">
            <li v-for="item in score.gates.unmet" :key="item">{{ item }}</li>
          </ul>
          <p v-else class="hint">无（仍需人工核对风险）</p>
        </div>
        <div>
          <p class="detail-title">主要加分</p>
          <ul class="bullet">
            <li v-for="item in score.reasons.positive" :key="item">{{ item }}</li>
          </ul>
        </div>
        <div>
          <p class="detail-title">主要扣分</p>
          <ul class="bullet">
            <li v-for="item in score.reasons.negative" :key="item">{{ item }}</li>
          </ul>
        </div>
      </div>

      <p class="hint">
        版本 {{ score.version }} · {{ score.hash }}；
        分数为研究假设，不构成买卖指令；B1/B3 评分未实现时整卡可能为“不可评估”。
      </p>
      <p v-for="note in score.credibility.notes" :key="note" class="hint">{{ note }}</p>
    </template>
    <StateBlock v-else state="empty" compact message="尚未生成三评分（需要先完成分析）" />
  </PanelCard>
</template>

<style scoped>
.summary-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
.summary-text { font-size: 12px; color: var(--text-muted); }
.advice { display: flex; align-items: center; justify-content: space-between; gap: 12px;
  border: 1px solid var(--border-color); border-left-width: 3px; border-radius: var(--radius-md);
  padding: 10px 12px; margin: 0 0 10px; }
.advice.tone-positive { border-left-color: var(--color-up); }
.advice.tone-caution { border-left-color: var(--color-warning); }
.advice.tone-negative { border-left-color: var(--color-down); }
.advice.tone-neutral, .advice.tone-unknown { border-left-color: var(--border-strong); }
.advice-label { margin: 0; font-size: 14px; font-weight: 600; }
.advice-action { margin: 2px 0 0; font-size: 12px; }
.advice-score { text-align: right; }
.advice-score .hint { display: block; margin-top: 2px; }
.advice-value { font-size: 24px; line-height: 1.1; }
.module-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
@media (max-width: 1200px) { .module-grid { grid-template-columns: 1fr; } }
.module-card { border: 1px solid var(--border-color); border-radius: var(--radius-md); padding: 10px 12px; }
.module-card header { display: flex; align-items: baseline; justify-content: space-between; gap: 8px; }
.module-card h4 { margin: 0; font-size: 13px; }
.module-score { font-size: 12px; color: var(--text-muted); }
.hint { margin: 4px 0 0; font-size: 12px; color: var(--text-muted); }
.vpa-split { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 8px; }
.split-title { margin: 0; font-size: 11px; color: var(--text-muted); }
.part-list { list-style: none; margin: 8px 0 0; padding: 0; display: grid; gap: 3px; }
.part-list li { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; }
.muted { color: var(--text-muted); }
.detail-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-top: 10px; }
@media (max-width: 1200px) { .detail-grid { grid-template-columns: 1fr; } }
.detail-title { margin: 0 0 4px; font-size: 12px; color: var(--text-muted); }
.bullet { margin: 0; padding-left: 16px; font-size: 12px; }
.mono { font-family: var(--font-mono); }
</style>
