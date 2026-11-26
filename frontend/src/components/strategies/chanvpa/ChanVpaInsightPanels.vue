<script setup lang="ts">
/**
 * ChanVPA 洞察四区块：今日提醒、事件明细、单股资金回测、1/3/5/10/20 日概率。
 *
 * 只做展示：不自行计算概率或收益；接口缺失/样本不足原样显示原因。
 */
import { computed } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import StateBlock from '../../../shared/components/StateBlock.vue'
import LineChart from '../../../shared/components/LineChart.vue'
import { formatNumber, formatPercent, formatRatioPercent, formatPrice } from '../../../shared/utils/format'
import type { ChanVpaInsight } from '../../../api/strategies/chanvpa'

const props = withDefaults(defineProps<{
  insight: ChanVpaInsight | null
  loading?: boolean
  error?: string | null
}>(), { loading: false, error: null })

const emit = defineEmits<{ retry: [] }>()

const severityMeta: Record<string, { label: string; type: 'danger' | 'warning' | 'info' }> = {
  critical: { label: '严重', type: 'danger' },
  warning: { label: '警告', type: 'warning' },
  info: { label: '提示', type: 'info' },
}

const basisLabels: Record<string, string> = {
  signal_type: '同类型信号',
  signal_direction: '同方向信号',
  base_rate: '全样本基准率',
}

const probabilityRows = computed(() => {
  const horizons = props.insight?.probabilities?.horizons ?? {}
  return ['1', '3', '5', '10', '20']
    .filter(key => horizons[key])
    .map(key => horizons[key])
})

const backtestMetrics = computed(() => props.insight?.backtest?.metrics ?? null)
const equityPoints = computed(() =>
  (props.insight?.backtest?.equity_curve ?? []).map(point => ({
    time: point.date,
    value: point.equity,
  })),
)
const backtestReady = computed(() =>
  props.insight?.backtest?.status === 'available' || props.insight?.backtest?.status === 'degraded',
)
const backtestSubtitle = computed(() => {
  const basis = props.insight?.backtest?.basis
  if (basis === 'structure_only') return '结构口径：含未过门槛 B2（仅研究）'
  if (basis === 'none') return '无可回测 B2：展示同期买入持有基准'
  return '仅使用通过门槛的可执行 B2'
})
const recommendation = computed(() => props.insight?.recommendation ?? null)
const recStatus = computed(() => {
  const state = recommendation.value?.state
  if (state === 'executable') return { status: 'available', label: '结构成立' }
  if (state === 'structure_only') return { status: 'degraded', label: '未过门槛' }
  return { status: 'unavailable', label: '无已确认信号' }
})
const degradedHorizons = computed(() => probabilityRows.value.filter(row => row.degraded))
const b2Events = computed(() => props.insight?.events.items ?? [])
const vpaEvents = computed(() => props.insight?.vpa_events?.items ?? [])
const eventsSubtitle = computed(() => {
  if (b2Events.value.length) return `共 ${b2Events.value.length} 个已确认 B2`
  if (vpaEvents.value.length) return `无 B2；显示最近 ${vpaEvents.value.length} 条量价事件`
  return '暂无可展示事件'
})
const benchmark = computed(() => props.insight?.backtest?.benchmark ?? null)
const benchmarkReady = computed(() => benchmark.value?.status === 'available')
const vpaStatusLabels: Record<string, string> = {
  observed: '已观察', confirmed: '已确认', pending: '待确认',
  failed: '已失效', expired: '已过期',
}
const vpaStatus = (status: string): string => vpaStatusLabels[status] ?? status
const probabilityStatus = computed(() => {
  const payload = props.insight?.probabilities
  if (!payload) return { status: 'unavailable', label: '不可用' }
  if ((payload.cohort_size ?? 0) === 0) return { status: 'degraded', label: '基准率（无信号样本）' }
  if (degradedHorizons.value.length) return { status: 'degraded', label: '条件样本不足' }
  return { status: 'available', label: '条件样本可用' }
})
const metric = (key: string): string => {
  const value = backtestMetrics.value?.[key]
  if (typeof value === 'number') return formatNumber(value, key === 'trade_count' ? 0 : 4)
  return value === null || value === undefined ? '—' : String(value)
}
</script>

<template>
  <div class="insight-grid">
    <PanelCard
      title="今日事件提醒"
      :subtitle="insight ? `数据日 ${insight.alerts.as_of}${insight.alerts.is_today ? '（最新完整交易日）' : ''}` : ''"
      :loading="loading" :error="error" :empty="!loading && !error && !insight"
      empty-text="尚未分析" @retry="emit('retry')"
    >
      <template v-if="insight">
        <div class="summary-row">
          <StatusTag :status="insight.alerts.is_today ? 'available' : 'degraded'"
                     :label="insight.alerts.is_today ? '最新交易日' : '非最新交易日'" />
          <span class="summary-text">{{ insight.alerts.summary }}</span>
        </div>
        <ul v-if="insight.alerts.items.length" class="alert-list">
          <li v-for="item in insight.alerts.items" :key="item.alert_id" class="alert-item">
            <el-tag :type="severityMeta[item.severity]?.type ?? 'info'" size="small" effect="dark">
              {{ severityMeta[item.severity]?.label ?? item.severity }}
            </el-tag>
            <div class="alert-body">
              <p class="alert-message">{{ item.message }}</p>
              <p v-if="item.action" class="alert-action">{{ item.action }}</p>
            </div>
            <span class="alert-date mono">{{ item.observed_on ?? '—' }}</span>
          </li>
        </ul>
        <p v-else class="empty-line">数据日没有新确认、失效或待确认事件。</p>
        <p v-if="!insight.alerts.items.length && vpaEvents.length" class="note-line">
          最近量价事件：{{ vpaEvents[0].label }} · {{ vpaEvents[0].date }}
        </p>
        <p v-for="note in insight.alerts.notes" :key="note" class="note-line">{{ note }}</p>
      </template>
    </PanelCard>

    <PanelCard
      title="事件明细" :subtitle="insight ? eventsSubtitle : ''"
      :loading="loading" :error="error" :empty="!loading && !error && !insight"
      empty-text="尚未分析" @retry="emit('retry')"
    >
      <template v-if="insight">
        <div v-if="!b2Events.length && vpaEvents.length" class="scroll-x">
          <table class="data-table">
            <thead>
              <tr><th>日期</th><th>量价事件</th><th>方向</th><th>状态</th></tr>
            </thead>
            <tbody>
              <tr v-for="event in vpaEvents" :key="`${event.date}|${event.kind}`">
                <td class="mono">{{ event.date }}</td>
                <td>{{ event.label }}</td>
                <td>{{ event.tone === 'up' ? '偏多' : event.tone === 'down' ? '偏空' : '中性' }}</td>
                <td>{{ vpaStatus(event.status) }}</td>
              </tr>
            </tbody>
          </table>
          <p class="note-line">窗口内没有已确认 B2，以上为最近量价事件（研究证据，不是买卖点）。</p>
        </div>
        <StateBlock v-else-if="!b2Events.length" state="empty" compact message="窗口内没有 B2，也没有可展示的量价事件" />
        <div v-else class="scroll-x">
          <table class="data-table">
            <thead>
              <tr>
                <th>确认日</th><th>观察日</th><th>评分</th><th>等级</th>
                <th>状态</th><th>可执行</th><th>未通过原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="event in insight.events.items" :key="event.event_id">
                <td class="mono">{{ event.confirmed_on ?? '—' }}</td>
                <td class="mono">{{ event.observed_on ?? '—' }}</td>
                <td class="mono">{{ formatNumber(event.score, 1) }}</td>
                <td class="mono">{{ event.grade ?? '—' }}</td>
                <td><StatusTag :status="event.status === 'invalidated' ? 'degraded' : 'completed'"
                               :label="event.status_label" /></td>
                <td>{{ event.executable ? '是' : '否' }}</td>
                <td class="reason-cell">{{ event.reason ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </PanelCard>

    <PanelCard
      title="单股资金回测" :subtitle="backtestSubtitle"
      :loading="loading" :error="error" :empty="!loading && !error && !insight"
      empty-text="尚未分析" @retry="emit('retry')"
    >
      <template v-if="insight">
        <StateBlock v-if="!backtestReady && !benchmarkReady" state="empty" compact
                    :message="insight.backtest.reason || '暂无可回测样本'" />
        <template v-else-if="!backtestReady">
          <p class="note-line">没有可回测的 B2，展示同期买入持有基准（不是策略收益）。</p>
          <div class="stat-grid">
            <StatCard label="同期买入持有" :value="formatPercent(benchmark?.total_return)" />
            <StatCard label="基准最大回撤" :value="formatRatioPercent(benchmark?.max_drawdown)" tone="warning" />
            <StatCard label="窗口根数" :value="String(benchmark?.bars ?? 0)" />
            <StatCard label="信号数" :value="String(insight.backtest.signal_count ?? 0)" />
          </div>
          <p class="note-line">{{ insight.backtest.reason }}</p>
        </template>
        <template v-else>
          <div class="stat-grid">
            <StatCard label="总收益" :value="formatPercent(backtestMetrics?.total_return)" />
            <StatCard label="最大回撤" :value="formatRatioPercent(backtestMetrics?.max_drawdown)" tone="warning" />
            <StatCard label="胜率" :value="formatRatioPercent(backtestMetrics?.win_rate)" />
            <StatCard label="回合数" :value="metric('trade_count')" />
          </div>
          <LineChart v-if="equityPoints.length > 1" :points="equityPoints" :height="180" />
          <p v-if="insight.backtest.note" class="note-line">{{ insight.backtest.note }}</p>
          <p class="note-line">
            口径：信号收盘后确认、次日开盘成交、T+1、含费用与滑点；成交价假设不等于可成交价。
          </p>
        </template>
      </template>
    </PanelCard>

    <PanelCard
      title="后续涨跌概率" subtitle="1 / 3 / 5 / 10 / 20 个交易日"
      :loading="loading" :error="error" :empty="!loading && !error && !insight"
      empty-text="尚未分析" @retry="emit('retry')"
    >
      <template v-if="insight">
        <div v-if="recommendation" class="summary-row">
          <StatusTag :status="recStatus.status" :label="recStatus.label" />
          <span class="summary-text">
            {{ recommendation.label }}
            <template v-if="recommendation.horizon"> · 视角 {{ recommendation.horizon }} 日</template>
            <template v-if="recommendation.grade"> · 评分 {{ formatNumber(recommendation.score, 1) }}（{{ recommendation.grade }}）</template>
          </span>
          <StatusTag v-if="recommendation.degraded" status="degraded" label="基准率降级" />
        </div>
        <div v-if="recommendation" class="prob-grid">
          <StatCard label="买入概率（上涨）" :value="formatRatioPercent(recommendation.buy_probability)"
                    tone="up" hint="历史频率，不构成指令" />
          <StatCard label="卖出概率（下跌）" :value="formatRatioPercent(recommendation.sell_probability)"
                    tone="down" hint="历史频率，不构成指令" />
          <StatCard label="持平概率" :value="formatRatioPercent(recommendation.flat_probability)" />
        </div>
        <p class="note-line">
          基于最新完整日线（{{ insight.as_of }}），不是盘中实时行情；概率为历史频率，不构成买卖指令。
        </p>
        <div class="summary-row">
          <StatusTag :status="probabilityStatus.status" :label="probabilityStatus.label" />
          <span class="summary-text">
            队列：已确认 B2（{{ insight.probabilities.cohort_size ?? 0 }} 个），
            最小样本 {{ insight.probabilities.min_samples ?? '—' }}
            <template v-if="degradedHorizons.length">；{{ degradedHorizons.length }} 个期限使用全样本基准率</template>
          </span>
        </div>
        <div v-if="probabilityRows.length" class="scroll-x">
          <table class="data-table">
            <thead>
              <tr>
                <th>期限</th><th>口径</th><th>样本</th><th>上涨</th>
                <th>下跌</th><th>平均收益</th><th>基准率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in probabilityRows" :key="row.horizon">
                <td class="mono">{{ row.horizon }} 日</td>
                <td>{{ basisLabels[row.basis] ?? row.basis }}</td>
                <td class="mono">
                  {{ row.sample_size }}<template v-if="row.degraded && row.base_sample_size">
                    （基准 {{ row.base_sample_size }}）</template>
                </td>
                <td class="mono">{{ formatRatioPercent(row.up_probability) }}</td>
                <td class="mono">{{ formatRatioPercent(row.down_probability) }}</td>
                <td class="mono">{{ formatPercent(row.mean_return) }}</td>
                <td class="mono">{{ formatRatioPercent(row.base?.up_probability) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <StateBlock v-else state="empty" compact message="暂无概率结果" />
        <p class="note-line">验证状态：{{ insight.probabilities.validation_status }}（样本内描述性频率）</p>
        <p v-for="note in insight.probabilities.notes" :key="note" class="note-line">{{ note }}</p>
      </template>
    </PanelCard>
  </div>
</template>

<style scoped>
.insight-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
@media (max-width: 1200px) { .insight-grid { grid-template-columns: 1fr; } }
.summary-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.summary-text { color: var(--text-muted); font-size: 12px; }
.alert-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.alert-item { display: grid; grid-template-columns: auto 1fr auto; gap: 8px; align-items: start; }
.alert-body { min-width: 0; }
.alert-message { margin: 0; font-size: 13px; }
.alert-action { margin: 2px 0 0; font-size: 12px; color: var(--text-muted); }
.alert-date { font-size: 11px; color: var(--text-muted); }
.empty-line, .note-line { margin: 6px 0 0; font-size: 12px; color: var(--text-muted); }
.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin-bottom: 8px; }
.prob-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 8px; }
@media (max-width: 1200px) { .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.scroll-x { overflow-x: auto; }
.data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.data-table th, .data-table td { padding: 6px 8px; border-bottom: 1px solid var(--border-color); text-align: left; }
.data-table th { color: var(--text-muted); font-weight: 500; white-space: nowrap; }
.reason-cell { max-width: 280px; color: var(--text-muted); }
.mono { font-family: var(--font-mono); }
</style>
