<script setup lang="ts">
import { computed } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import LineChart from '../../../shared/components/LineChart.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import {
  formatNumber, formatPercent, formatPrice,
} from '../../../shared/utils/format'
import {
  chanDirectionLabels, chanExitLabel, chanLabel, chanSignalLabels, chanStatusLabels,
} from '../../../shared/utils/chanLabels'
import type {
  ChanBacktestTrade, ChanHorizonProbability, ChanInsight, ChanInsightAlert,
  ChanInsightEvent,
} from '../../../api/strategies/chan'

const props = withDefaults(defineProps<{
  insight: ChanInsight | null
  loading?: boolean
  error?: string | null
  securityName?: string
  levelNote?: string
  replayMode?: boolean
  sections?: string[]
  expanding?: boolean
  poolScope?: string
}>(), {
  loading: false,
  error: null,
  securityName: '',
  levelNote: '',
  replayMode: false,
  sections: () => ['alerts', 'events', 'backtest', 'probability'],
  expanding: false,
  poolScope: '',
})

function has(section: string): boolean {
  return props.sections.includes(section)
}

const emit = defineEmits<{ retry: []; expand: [] }>()

const SIGNAL_LABELS = chanSignalLabels
const DIRECTION_LABELS = chanDirectionLabels
const STATUS_LABELS = chanStatusLabels
const ALERT_KIND_LABELS: Record<string, string> = {
  confirmed_buy: '买点确认', confirmed_sell: '卖点确认',
  pending_buy: '买点待确认', pending_sell: '卖点待确认',
  trailing_stop: '移动止损', invalidation_break: '跌破失效价',
}
const BASIS_LABELS: Record<string, string> = {
  signal_type: '同类型信号', signal_direction: '同方向信号', base_rate: '全样本基准',
}
const STAGE_LABELS: Record<string, string> = {
  startup: '启动', main_up: '主升', pullback: '回抽',
  divergence: '背驰段', unclear: '不明确',
}

const alerts = computed<ChanInsightAlert[]>(() => props.insight?.alerts.items ?? [])
const events = computed<ChanInsightEvent[]>(() =>
  [...(props.insight?.events.items ?? [])]
    .sort((left, right) => String(right.confirmed_on ?? right.observed_on ?? '')
      .localeCompare(String(left.confirmed_on ?? left.observed_on ?? '')))
    .slice(0, 40))
const backtest = computed(() => props.insight?.backtest ?? null)
const metrics = computed(() => backtest.value?.metrics ?? null)
const trades = computed<ChanBacktestTrade[]>(() =>
  [...(backtest.value?.trades ?? [])]
    .sort((left, right) => String(right.entry_dt).localeCompare(String(left.entry_dt))))
const equityPoints = computed(() => (backtest.value?.equity_curve ?? [])
  .map(point => ({ time: point.date, value: point.equity })))
const openPosition = computed(() => backtest.value?.open_position ?? null)
const probability = computed(() => props.insight?.probability ?? null)
const probabilityRows = computed<ChanHorizonProbability[]>(() => {
  const payload = probability.value
  if (!payload) return []
  return ['1', '3', '5', '10', '20']
    .map(key => payload.horizons[key])
    .filter((item): item is ChanHorizonProbability => Boolean(item))
})
const latestEvent = computed(() => events.value[0] ?? null)
const auditsFailed = computed(() =>
  Boolean(backtest.value?.audit && !backtest.value.audit.passed))

const securityId = computed(() => {
  const raw = props.insight?.meta.symbol || ''
  return /^(SH|SZ|BJ)\d{6}$/.test(raw) ? `${raw.slice(0, 2)}:${raw.slice(2)}` : raw
})
const alertSubtitle = computed(() => {
  const payload = props.insight
  if (!payload) return 'EVENT ALERTS'
  return `${payload.alerts.summary}${payload.alerts.is_today ? ' · 今日' : ' · 最近数据日'}`
})
const backtestSubtitle = computed(() => {
  const config = backtest.value?.config as Record<string, unknown> | undefined
  if (!config) return 'SINGLE STOCK · RESEARCH'
  return `单股 · 初始 ${formatNumber(config.initial_cash, 0)} · ${config.stop_mode === 'trailing' ? `移动止损 ${percent(Number(config.trail_pct))}` : `止损 ${config.stop_mode}`}`
})
const probabilitySubtitle = computed(() => probability.value
  ? `${probability.value.as_of || '—'} · ${BASIS_LABELS[probability.value.horizons?.['1']?.basis ?? ''] || '历史频率'}`
  : 'HORIZON PROBABILITY')

function signalLabel(kind: string): string {
  return chanLabel(SIGNAL_LABELS, kind)
}

function directionLabel(direction: string): string {
  return chanLabel(DIRECTION_LABELS, direction)
}

function statusLabel(status: string): string {
  return chanLabel(STATUS_LABELS, status)
}

function alertKindLabel(kind: string): string {
  return ALERT_KIND_LABELS[kind] || kind || '—'
}

function basisLabel(basis: string): string {
  return BASIS_LABELS[basis] || basis || '—'
}

function exitLabel(trade: ChanBacktestTrade): string {
  if (trade.status === 'open') return '持有中'
  return chanExitLabel(trade.exit_reason, trade.return_pct)
}

/** 退出原因悬浮说明：移动止损并非亏损，需给出触发阈值与持仓峰值。 */
function exitTitle(trade: ChanBacktestTrade): string {
  if (trade.status === 'open') return '未平仓'
  const parts = [exitLabel(trade)]
  if (trade.exit_reason === 'trailing_stop') {
    parts.push('回撤触发')
  }
  if (trade.exit_stop_price != null) {
    parts.push(`触发阈值 ${formatPrice(trade.exit_stop_price)}`)
  }
  if (trade.exit_peak_price != null) {
    parts.push(`持仓峰值 ${formatPrice(trade.exit_peak_price)}`)
  }
  return parts.join(' · ')
}

function alertTone(severity: string): 'danger' | 'warning' | 'info' {
  if (severity === 'critical') return 'danger'
  if (severity === 'warning') return 'warning'
  return 'info'
}

function directionClass(direction: string): string {
  return direction === 'bullish' ? 'up' : direction === 'bearish' ? 'down' : 'flat'
}

function horizonLabel(horizon: number): string {
  return horizon === 1 ? '明日' : `${horizon} 日`
}

/** 概率/回撤/胜率等非方向数值：不加正号。 */
function percent(value: number | null | undefined): string {
  const parsed = Number(value)
  if (value == null || !Number.isFinite(parsed)) return '—'
  return `${formatNumber(parsed * 100, 2)}%`
}

function evidenceText(event: ChanInsightEvent): string {
  const evidence = event.evidence || {}
  const parts: string[] = []
  if (evidence.zs_uid) parts.push(`中枢 ${evidence.zs_uid}`)
  if (typeof evidence.c_area === 'number' && typeof evidence.b_area === 'number') {
    parts.push(`力度 ${formatNumber(evidence.c_area, 2)}/${formatNumber(evidence.b_area, 2)}`)
  }
  if (evidence.pull_low != null) parts.push(`回抽 ${formatPrice(evidence.pull_low)}`)
  if (evidence.zg != null) parts.push(`ZG ${formatPrice(evidence.zg)}`)
  const obs = (evidence.obs || {}) as Record<string, unknown>
  const zero = (obs.zero_axis || {}) as Record<string, unknown>
  const pull = (obs.pullback_zero || {}) as Record<string, unknown>
  const stage = (obs.trend_stage || {}) as Record<string, unknown>
  if (zero.status === 'ok' && typeof zero.below_zero === 'boolean') {
    parts.push(zero.below_zero ? '0轴下方' : '0轴上方')
  }
  if (pull.status === 'ok' && typeof pull.touched === 'boolean') {
    parts.push(pull.touched ? '中枢已回拉0轴' : '中枢未回拉0轴')
  } else if (pull.status === 'unavailable') {
    parts.push('回拉不可判定')
  }
  if (typeof stage.stage === 'string') {
    parts.push(`阶段 ${STAGE_LABELS[stage.stage] ?? stage.stage}`)
  }
  return parts.join(' · ') || '—'
}

function tradePnl(trade: ChanBacktestTrade): string {
  if (trade.status === 'open') return formatNumber(trade.unrealized_pnl, 2)
  return formatNumber(trade.pnl, 2)
}

function tradePnlClass(trade: ChanBacktestTrade): string {
  const value = trade.status === 'open' ? trade.unrealized_pnl : trade.pnl
  if (value == null || value === 0) return 'flat'
  return value > 0 ? 'up' : 'down'
}

function signalText(event: ChanInsightEvent | null): string {
  if (!event) return '—'
  return `${signalLabel(event.kind)} · ${directionLabel(event.direction)} · ${
    event.confirmed_on || event.observed_on || '—'}`
}
</script>

<template>
  <div class="chan-insight">
    <p v-if="levelNote" class="level-note">{{ levelNote }}</p>
  <PanelCard v-if="has('alerts') && !replayMode" title="今日事件提醒" :subtitle="alertSubtitle" :loading="loading"
               :error="error" @retry="emit('retry')">
      <template #extra>
        <StatusTag v-if="insight" :status="insight.status" />
        <span v-if="insight" class="mono muted">{{ insight.alerts.as_of || '—' }}</span>
      </template>
      <div v-if="alerts.length" class="alert-list">
        <article v-for="alert in alerts" :key="alert.alert_id" class="alert-row">
          <div class="row alert-head">
            <el-tag size="small" :type="alertTone(alert.severity)" effect="plain">
              {{ alert.severity === 'critical' ? '重要' : alert.severity === 'warning' ? '关注' : '提示' }}
            </el-tag>
            <strong class="alert-kind">{{ alertKindLabel(alert.kind) }}</strong>
            <span class="mono" :class="directionClass(alert.direction)">
              {{ directionLabel(alert.direction) }}
            </span>
            <span class="mono muted">{{ alert.observed_on || '—' }}</span>
          </div>
          <p class="alert-message">{{ alert.message }}</p>
          <p v-if="alert.action" class="muted alert-action">{{ alert.action }}</p>
        </article>
      </div>
      <p v-else-if="!loading && !error" class="muted empty-note">
        {{ insight?.alerts.summary || '暂无事件提醒' }}
      </p>
      <p v-for="note in insight?.alerts.notes ?? []" :key="note" class="muted note">{{ note }}</p>
      <p v-if="latestEvent" class="muted latest-event">
        最近事件：{{ signalText(latestEvent) }}
        <span class="mono">触发 {{ formatPrice(latestEvent.price_trigger) }} · 失效 {{ formatPrice(latestEvent.price_invalidate) }}</span>
      </p>
    </PanelCard>

    <PanelCard v-if="has('events')" title="缠论事件" :subtitle="`${insight?.events.count ?? 0} 条 · 按确认日倒序`"
               :loading="loading" :error="error"
               :empty="!loading && !error && !events.length"
               empty-text="当前有数据的历史窗口没有买卖点事件" @retry="emit('retry')">
      <div v-if="events.length" class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr>
              <th>观察日</th><th>确认日</th><th>类型</th><th>方向</th><th>状态</th>
              <th>触发价</th><th>失效价</th><th>强度</th><th>说明</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="event in events" :key="event.event_id">
              <td class="mono">{{ event.observed_on || '—' }}</td>
              <td class="mono">{{ event.confirmed_on || '—' }}</td>
              <td><span class="kind-badge" :class="directionClass(event.direction)">{{ signalLabel(event.kind) }}</span></td>
              <td :class="directionClass(event.direction)">{{ directionLabel(event.direction) }}</td>
              <td>{{ statusLabel(event.status) }}</td>
              <td class="mono">{{ formatPrice(event.price_trigger) }}</td>
              <td class="mono">{{ formatPrice(event.price_invalidate) }}</td>
              <td class="mono">{{ formatNumber(event.strength, 2) }}</td>
              <td class="muted">{{ evidenceText(event) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>

    <PanelCard v-if="has('backtest') && !replayMode" title="单股资金回测" :subtitle="backtestSubtitle" :loading="loading"
               :error="error || (backtest?.status === 'unavailable' ? backtest.errors.join('；') : null)"
               :empty="!loading && !error && !backtest?.equity_curve?.length"
               empty-text="回测窗口不足 120 根已完成日线" @retry="emit('retry')">
      <template #extra>
        <SecurityTag v-if="securityId" :security-id="securityId" :name="securityName" />
        <StatusTag v-if="backtest" :status="auditsFailed ? 'degraded' : backtest.status" />
      </template>
      <template v-if="metrics">
        <div class="metric-grid">
          <StatCard label="总收益" :value="formatPercent(metrics.total_return)" tone="primary" />
          <StatCard label="最大回撤" :value="percent(metrics.max_drawdown)" />
          <StatCard label="已平回合" :value="formatNumber(metrics.trade_count, 0)" hint="只统计已平仓" />
          <StatCard label="胜率" :value="percent(metrics.win_rate)" />
          <StatCard label="盈亏比" :value="formatNumber(metrics.profit_factor, 2)" />
          <StatCard label="期末权益" :value="formatNumber(metrics.final_equity, 2)" />
        </div>
        <div class="equity-block">
          <div class="row equity-head">
            <span class="muted">资金曲线（每日收盘）</span>
            <span class="muted">
              买入持有 {{ formatPercent(backtest?.benchmark.total_return) }} ·
              未平仓 {{ openPosition ? `${formatNumber(openPosition.entry_shares, 0)} 股` : '无' }}
            </span>
          </div>
          <LineChart :points="equityPoints" :height="190" tone="primary" />
        </div>
        <p v-if="auditsFailed" class="audit-warn">
          对账未通过：{{ backtest?.audit.issues.join('；') || '指标与逐笔台账不一致' }}
        </p>
        <p v-else-if="backtest?.audit" class="muted audit-ok">逐笔对账通过：现金+持仓=净值，已实现+未实现=权益变化。</p>
        <div class="scroll-x trade-scroll">
          <table class="quant-table">
            <thead>
              <tr>
                <th>状态</th><th>信号</th><th>买入日</th><th>买入价</th><th>股数</th>
                <th>卖出日</th><th>卖出价</th><th>退出</th><th>净盈亏</th><th>收益率</th><th>持仓</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="trade in trades" :key="`${trade.entry_dt}-${trade.signal_uid}`">
                <td>{{ trade.status === 'open' ? '未平仓' : '已平仓' }}</td>
                <td>{{ signalLabel(trade.signal_type) }}</td>
                <td class="mono">{{ trade.entry_dt.slice(0, 10) }}</td>
                <td class="mono">{{ formatPrice(trade.entry_price) }}</td>
                <td class="mono">{{ formatNumber(trade.entry_shares, 0) }}</td>
                <td class="mono">{{ trade.exit_dt ? trade.exit_dt.slice(0, 10) : '—' }}</td>
                <td class="mono">{{ trade.exit_price == null ? '—' : formatPrice(trade.exit_price) }}</td>
                <td :title="exitTitle(trade)">
                  {{ exitLabel(trade) }}
                </td>
                <td class="mono" :class="tradePnlClass(trade)">{{ tradePnl(trade) }}</td>
                <td class="mono" :class="tradePnlClass(trade)">{{ formatPercent(trade.return_pct) }}</td>
                <td class="mono">{{ trade.holding_days ?? '—' }} 天</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="muted note">
          信号收盘确认、下一交易日开盘成交；含佣金/印花税/过户费/滑点、T+1、整手与涨跌停约束。
          未平仓计入净值，但不计入胜率与已平回合。
          “回撤触发”指收盘价从持仓期最高收盘回撤超过设定比例后次日开盘卖出：
          <strong>盈利离场显示为“移动止盈”，亏损离场显示为“移动止损”</strong>（存储原因统一为 trailing_stop，
          不影响统计口径）；悬停“退出”列可查看触发阈值与持仓峰值。
        </p>
      </template>
    </PanelCard>

    <PanelCard v-if="has('probability')" title="后续涨跌概率" :subtitle="probabilitySubtitle" :loading="loading"
               :error="error" :empty="!loading && !error && !probabilityRows.length"
               empty-text="历史样本不足，暂无法估计后续概率" @retry="emit('retry')">
      <template #extra>
        <el-tag v-if="probability?.signal" size="small" effect="plain">
          最新信号 {{ signalLabel(probability.signal.kind) }} ·
          {{ directionLabel(probability.signal.direction) }} ·
          {{ probability.signal.confirmed_on }}
        </el-tag>
        <el-tag v-else size="small" type="info" effect="plain">无最新确认信号</el-tag>
        <el-button size="small" :loading="expanding" @click="emit('expand')">扩大池化样本</el-button>
      </template>
      <div v-if="probabilityRows.length" class="probability-grid">
        <article v-for="item in probabilityRows" :key="item.horizon" class="probability-card"
                 :class="{ headline: item.horizon === 1 }">
          <div class="row probability-head">
            <strong>{{ horizonLabel(item.horizon) }}</strong>
            <span class="muted">{{ item.status === 'insufficient_samples' ? '样本不足' : basisLabel(item.basis) }}</span>
          </div>
          <div class="probability-main">
            <template v-if="item.status === 'insufficient_samples'">
              <template v-if="item.pooled && item.pooled.up_probability != null">
                <span class="probability-up up">{{ percent(item.pooled.up_probability) }}</span>
                <span class="muted">上涨（全市场池化）</span>
              </template>
              <span v-else class="probability-up muted">样本不足（n={{ item.sample_size }}）</span>
            </template>
            <template v-else>
              <span class="probability-up up">{{ percent(item.up_probability) }}</span>
              <span class="muted">上涨</span>
            </template>
          </div>
          <div class="probability-sub">
            <span class="down">下跌 {{ percent(item.down_probability) }}</span>
            <span>持平 {{ percent(item.flat_probability) }}</span>
          </div>
          <div class="probability-bar" :title="`上涨 ${percent(item.up_probability)} / 持平 ${percent(item.flat_probability)} / 下跌 ${percent(item.down_probability)}`">
            <span class="seg up" :style="{ width: `${Math.max(0, Math.min(100, (item.up_probability ?? 0) * 100))}%` }" />
            <span class="seg flat" :style="{ width: `${Math.max(0, Math.min(100, (item.flat_probability ?? 0) * 100))}%` }" />
            <span class="seg down" :style="{ width: `${Math.max(0, Math.min(100, (item.down_probability ?? 0) * 100))}%` }" />
          </div>
          <p class="probability-meta">
            <template v-if="item.status === 'insufficient_samples' && item.pooled">
              个股样本 {{ item.sample_size }}（不足）· 池化样本 {{ item.pooled.sample_size }}
              · 全市场{{ basisLabel(item.pooled.basis) }}口径
            </template>
            <template v-else>
              样本 {{ item.sample_size }}
              <template v-if="item.effective_sample != null">· 有效 {{ item.effective_sample }}</template>
              <template v-if="item.status !== 'insufficient_samples'">
                · 基准上涨 {{ percent(item.base.up_probability) }}
              </template>
            </template>
            <el-tag v-if="(item.sample_size ?? 0) < 30" size="small" type="warning" effect="plain">参考性弱</el-tag>
          </p>
          <p v-if="item.up_interval_95" class="probability-ci">
            95% 区间 {{ percent(item.up_interval_95[0]) }} ~ {{ percent(item.up_interval_95[1]) }}
          </p>
          <p class="probability-edge" :class="(item.edge ?? 0) >= 0 ? 'up' : 'down'">
            相对基准 {{ formatPercent(item.edge) }}
          </p>
        </article>
      </div>
      <p v-if="!probability?.signal" class="muted note">
        没有已确认的缠论买卖点，以上为全样本基准频率；不是个股方向判断。
      </p>
      <ul v-if="probability?.notes?.length" class="probability-notes">
        <li v-for="note in probability.notes" :key="note" class="muted">{{ note }}</li>
      </ul>
      <p class="muted note">
        个股样本上限 = 该股历史已确认买点数（日线 2020-01-02 起），无法靠重算增加；
        「扩大池化样本」= 把扫描范围扩到全市场，只增加池化样本
        <template v-if="poolScope">（当前 {{ poolScope }}）</template>。
      </p>
      <p class="muted note">
        概率为历史条件频率（同类型/同方向样本不足时降级到基准），未做样本外验证，不构成收益承诺。
      </p>
    </PanelCard>
  </div>
</template>

<style scoped>
.chan-insight {
  display: grid;
  gap: 12px;
  min-width: 0;
}

.alert-list { display: grid; gap: 8px; }
.alert-row {
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}
.alert-head { align-items: center; gap: 8px; flex-wrap: wrap; }
.alert-kind { font-size: 13px; }
.alert-message { margin: 6px 0 0; font-size: 12px; line-height: 1.6; }
.alert-action { margin: 4px 0 0; font-size: 11px; }
.latest-event { margin: 10px 0 0; font-size: 11.5px; }
.note { margin: 8px 0 0; font-size: 11px; line-height: 1.7; }
.empty-note { margin: 0; font-size: 12px; }

.kind-badge {
  display: inline-block;
  padding: 0 6px;
  border: 1px solid currentColor;
  border-radius: var(--radius-sm);
  font-size: 11px;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
@media (min-width: 1800px) { .metric-grid { grid-template-columns: repeat(6, minmax(0, 1fr)); } }
@media (max-width: 720px) { .metric-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }

.equity-block { margin-top: 12px; }
.equity-head { justify-content: space-between; align-items: baseline; margin-bottom: 4px; font-size: 11px; }
.audit-ok { margin: 6px 0 0; font-size: 11px; }
.audit-warn { margin: 6px 0 0; font-size: 11px; color: var(--color-danger, #f43f5e); }
.trade-scroll { max-height: 320px; overflow: auto; margin-top: 10px; }

.probability-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}
@media (max-width: 1200px) { .probability-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 720px) { .probability-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }

.probability-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  min-width: 0;
}
.probability-card.headline { border-color: var(--color-primary); background: var(--color-primary-soft); }
.probability-head { justify-content: space-between; align-items: baseline; font-size: 12px; }
.probability-main { display: flex; align-items: baseline; gap: 6px; }
.probability-up { font-size: 22px; font-weight: 600; }
.probability-sub { display: flex; justify-content: space-between; gap: 6px; font-size: 11px; }
.probability-bar {
  display: flex;
  width: 100%;
  height: 5px;
  overflow: hidden;
  border-radius: 3px;
  background: var(--border-color);
}
.probability-bar .seg { display: block; height: 100%; }
.probability-bar .seg.up { background: var(--color-up); }
.probability-bar .seg.down { background: var(--color-down); }
.probability-bar .seg.flat { background: var(--text-muted); }
.probability-meta, .probability-ci, .probability-edge { margin: 0; font-size: 10.5px; color: var(--text-muted); }
.probability-edge { font-size: 11px; }
.probability-notes { margin: 8px 0 0; padding-left: 18px; font-size: 10.5px; line-height: 1.6; }

.mono { font-family: var(--font-mono); }
.row { display: flex; }
.muted { color: var(--text-muted); }
.level-note { margin: 0 0 8px; font-size: 12px; color: var(--text-muted); }
</style>
