<script setup lang="ts">
import { computed } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import LineChart from '../../../shared/components/LineChart.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import { formatNumber, formatPercent, formatPrice, formatRatioPercent } from '../../../shared/utils/format'
import type { DragonInsight } from '../../../api/strategies/dragon'

const props = withDefaults(defineProps<{
  insight?: DragonInsight | null
  loading?: boolean
  error?: string | null
}>(), { insight: null, loading: false, error: null })

const events = computed(() => props.insight?.events.items ?? [])
const alerts = computed(() => props.insight?.alerts.items ?? [])
const metrics = computed(() => props.insight?.backtest.metrics ?? {})
const trades = computed(() => props.insight?.backtest.trades ?? [])
const probabilityRows = computed(() => {
  const horizons = props.insight?.probability.horizons ?? {}
  return Object.values(horizons).sort((a, b) => a.horizon - b.horizon)
})
const equityPoints = computed(() => (props.insight?.backtest.equity_curve ?? [])
  .map(point => ({ time: point.date, value: point.equity })))
const eventTypeLabels: Record<string, string> = {
  leader_first: '龙头首板',
  top_risk: '顶部风险',
  second_wave_trigger: '第二春启动',
  second_wave_watch: '第二春观察',
  limit_up: '涨停',
  second_wave_breakout: '突破 A 浪',
  second_wave_ignition: '洗盘点火',
}
const stageLabels: Record<string, string> = {
  candidate: '候选',
  leader: '龙头',
  top_risk: '顶部风险',
  second_wave_watch: '第二春观察',
  second_wave_triggered: '第二春启动',
}
function label(map: Record<string, string>, value: string | undefined): string {
  return value ? (map[value] ?? value) : '—'
}
</script>

<template>
  <div class="insight-panels">
    <PanelCard title="今日事件提醒" :subtitle="insight ? `数据日 ${insight.as_of}` : ''"
               :loading="loading" :error="error"
               :empty="!loading && !error && !alerts.length" empty-text="当前无事件提醒">
      <p v-if="insight" class="muted">{{ insight.alerts.note }}</p>
      <ul v-if="alerts.length" class="event-list">
        <li v-for="event in alerts" :key="event.event_id">
          <StatusTag :status="event.stage" :label="label(stageLabels, event.stage)" />
          <strong>{{ event.name || event.security_id }}</strong>
          <span class="muted">{{ label(eventTypeLabels, event.event_type) }} · {{ event.reason }}</span>
        </li>
      </ul>
    </PanelCard>

    <PanelCard title="事件明细" :subtitle="`${insight?.events.count ?? 0} 条 · 按日期倒序`"
               :loading="loading" :error="error"
               :empty="!loading && !error && !events.length">
      <el-table :data="events" size="small" height="260">
        <el-table-column prop="event_date" label="日期" width="110" />
        <el-table-column prop="security_id" label="证券" width="120" />
        <el-table-column label="类型" width="120">
          <template #default="{ row }">{{ label(eventTypeLabels, row.event_type) }}</template>
        </el-table-column>
        <el-table-column label="阶段" width="110">
          <template #default="{ row }">{{ label(stageLabels, row.stage) }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="160" />
      </el-table>
    </PanelCard>

    <PanelCard title="单股资金回测"
               :subtitle="insight ? `初始 ${formatPrice(insight.backtest.metrics.initial_cash)} · T+1 · 涨停不买/跌停不卖` : ''"
               :loading="loading" :error="error"
               :empty="!loading && !error && !equityPoints.length">
      <div class="stat-row">
        <StatCard label="总收益" :value="formatPercent(metrics.total_return)" tone="primary" />
        <StatCard label="年化" :value="formatPercent(metrics.annualized)" />
        <StatCard label="最大回撤" :value="formatPercent(metrics.max_drawdown)" tone="down" />
        <StatCard label="胜率" :value="formatRatioPercent(metrics.win_rate)" />
        <StatCard label="交易数" :value="formatNumber(metrics.trade_count, 0)" />
      </div>
      <LineChart v-if="equityPoints.length" :points="equityPoints" :height="200" tone="primary" />
      <el-table :data="trades" size="small" height="200" class="trade-table">
        <el-table-column prop="entry_date" label="买入" width="110" />
        <el-table-column prop="exit_date" label="卖出" width="110" />
        <el-table-column label="收益" width="100">
          <template #default="{ row }">{{ formatPercent(row.return) }}</template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="120" />
      </el-table>
      <p v-if="insight?.backtest.audit && !insight.backtest.audit.passed" class="muted">
        对账未通过：{{ insight.backtest.audit.issues.join('；') || '未知原因' }}
      </p>
      <p v-if="insight?.backtest.errors?.length" class="muted">
        拒单/风险事件：{{ insight.backtest.errors.join('；') }}
      </p>
    </PanelCard>

    <PanelCard title="后续涨跌概率"
               :subtitle="insight ? `样本内历史频率 · 最少 ${insight.probability.min_condition_samples} 样本` : ''"
               :loading="loading" :error="error"
               :empty="!loading && !error && !probabilityRows.length">
      <div class="probability-grid">
        <article v-for="row in probabilityRows" :key="row.horizon" class="probability-card">
          <header class="row">
            <strong>{{ row.horizon }} 日</strong>
            <StatusTag :status="row.degraded ? 'degraded' : 'completed'"
                       :label="row.basis === 'baseline' ? '基准降级' : '信号样本'" />
          </header>
          <div class="metric">{{ formatRatioPercent(row.probability) }}</div>
          <p class="muted">
            样本 {{ row.samples }} · 上涨 {{ row.wins }} 次 ·
            均值 {{ formatPercent(row.mean_return) }}
          </p>
          <p v-if="row.interval" class="muted">
            Wilson 95%：{{ formatRatioPercent(row.interval.low) }} ~ {{ formatRatioPercent(row.interval.high) }}
          </p>
          <p v-if="row.basis_fallback" class="muted">{{ row.basis_fallback }}</p>
          <p v-if="row.signal_stats" class="muted">
            信号样本 {{ row.signal_stats.samples }}（不足，已用全样本基准）
          </p>
        </article>
      </div>
      <p class="muted">概率为样本内描述性频率，未做样本外验证，不构成收益承诺。</p>
    </PanelCard>
  </div>
</template>

<style scoped>
.insight-panels { display: grid; gap: 16px; }
.event-list { margin: 8px 0 0; padding-left: 18px; display: grid; gap: 6px; }
.stat-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; margin-bottom: 12px; }
.trade-table { margin-top: 12px; }
.probability-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }
.probability-card { border: 1px solid var(--el-border-color); border-radius: 8px; padding: 12px; }
.row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.muted { color: var(--el-text-color-secondary); font-size: 12px; }
</style>
