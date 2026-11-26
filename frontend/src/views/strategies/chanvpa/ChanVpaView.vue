<script setup lang="ts">
/**
 * ChanVPA 策略页：缠论结构 + VPA 量价 → B2 评分与四区块洞察。
 *
 * 数据契约：`GET /chanvpa/api/defaults`、`POST /chanvpa/api/analyze`。
 * 只读：不提交订单、不写库。窗口天数默认来自参数快照，页面可调并给出建议。
 */
import { computed, onMounted, ref } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import StateBlock from '../../../shared/components/StateBlock.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import SecuritySearch from '../../../shared/components/SecuritySearch.vue'
import KlineChart from '../../../shared/components/KlineChart.vue'
import ChanVpaInsightPanels from '../../../components/strategies/chanvpa/ChanVpaInsightPanels.vue'
import ChanVpaRankCard from '../../../components/strategies/chanvpa/ChanVpaRankCard.vue'
import ChanVpaScoreSystemCard from '../../../components/strategies/chanvpa/ChanVpaScoreSystemCard.vue'
import { toChanLayers, toChartBars, toChartMarkers } from '../../../components/strategies/chanvpa/chartMapping'
import {
  analyzeChanVpa, getChanVpaDefaults,
  type ChanVpaAnalysis, type ChanVpaChart, type ChanVpaDefaults, type ChanVpaSignal,
} from '../../../api/strategies/chanvpa'
import { errorMessage } from '../../../shared/api/client'
import { rememberRecent } from '../../../shared/utils/recentSecurities'
import {
  readLastSecurity, readWindowDays, writeLastSecurity, writeWindowDays,
} from './lastViewed'
import { formatNumber, formatRatioPercent, formatPrice } from '../../../shared/utils/format'

const defaults = ref<ChanVpaDefaults | null>(null)
const symbol = ref('SH:600000')
const windowDays = ref(730)
const result = ref<ChanVpaAnalysis | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)
const defaultsError = ref<string | null>(null)

const selected = computed<ChanVpaSignal | null>(() => result.value?.signals[0] ?? null)

const chart = computed<ChanVpaChart | null>(() => result.value?.chart ?? null)
const chartBars = computed(() => toChartBars(chart.value))
const chartLayers = computed(() => toChanLayers(chart.value))
const chartMarkers = computed(() => toChartMarkers(chart.value))
const chartReady = computed(() => chart.value?.status === 'available' && chartBars.value.length > 0)
const showMarkers = ref(true)
const structure = computed(() => result.value?.structure ?? null)
const positionLabel = computed(() => {
  const position = structure.value?.position
  if (position === 'above') return '中枢上方'
  if (position === 'inside') return '中枢内'
  if (position === 'below') return '中枢下方'
  return '—'
})
const signalCountText = computed(() => {
  const counts = structure.value?.signal_counts ?? {}
  return ['B1', 'B2', 'B3', 'S1', 'S2', 'S3'].map(key => `${key} ${counts[key] ?? 0}`).join(' / ')
})
const chartViewportKey = computed(() =>
  `${result.value?.security_id ?? ''}|${result.value?.analysis_window_days ?? ''}|${result.value?.as_of_date ?? ''}`)

const windowHint = computed(() => {
  const value = windowDays.value
  if (value < 365) return '不足一年：可能低于最少 250 根，多数证券会不可用，不建议'
  if (value < 730) return '短于默认 730 天：结构上下文较短，仅适合快速查看最近形态'
  if (value === 730) return '默认：约 485 根，适合 B2 回调与常规结构分析'
  if (value <= 1095) return '较长：约 725 根，适合需要更完整中枢序列的 B1/B3 研究'
  return '长历史研究：接近 2000 根上限，计算更慢，需核对实际覆盖区间'
})

async function loadDefaults(): Promise<void> {
  try {
    const payload = await getChanVpaDefaults()
    defaults.value = payload
    symbol.value = readLastSecurity() ?? payload.security_id
    windowDays.value = readWindowDays() ?? payload.window_days
    defaultsError.value = null
  } catch (err) {
    defaultsError.value = errorMessage(err)
  }
}

function selectSecurity(securityId: string): void {
  symbol.value = securityId
  void analyze()
}

async function analyze(): Promise<void> {
  const security = symbol.value.trim().toUpperCase().replace(/^(SH|SZ|BJ)(\d{6})$/, '$1:$2')
  if (!/^(SH|SZ|BJ):\d{6}$/.test(security)) {
    error.value = '请输入 A 股证券代码，如 SH:600000'
    return
  }
  loading.value = true
  error.value = null
  try {
    result.value = await analyzeChanVpa({
      security_id: security,
      window_days: windowDays.value,
      include_insight: true,
    })
    writeLastSecurity(security)
    writeWindowDays(windowDays.value)
    rememberRecent(security, result.value.name || '')
  } catch (err) {
    result.value = null
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  await loadDefaults()
  await analyze()
})
</script>

<template>
  <div class="chanvpa-page">
    <PanelCard title="ChanVPA 策略" subtitle="CHAN STRUCTURE + VPA · B2 单股研究"
               :error="defaultsError" @retry="loadDefaults">
      <div class="controls">
        <SecuritySearch v-model="symbol" format="colon" width="190px"
                        placeholder="代码或名称，如 600000" @select="analyze" @enter="analyze" />
        <div class="window-control">
          <span class="control-label">分析窗口</span>
          <el-input-number v-model="windowDays" :min="defaults?.min_window_days ?? 250"
                           :max="defaults?.max_window_days ?? 3650" :step="30" size="small" />
          <span class="control-unit">自然日</span>
        </div>
        <el-button type="primary" size="small" :loading="loading" @click="analyze">开始分析</el-button>
        <span class="window-hint">{{ windowHint }}</span>
      </div>

      <div v-if="result" class="meta-row">
        <SecurityTag :security-id="result.security_id" :name="result.name" />
        <StatusTag :status="result.status" />
        <span class="meta-text">分析日 {{ result.as_of_date }}</span>
        <span class="meta-text">窗口 {{ result.analysis_window_days }} 天 / {{ result.bars }} 根</span>
        <span class="meta-text">{{ result.window[0] }} ~ {{ result.window[1] }}</span>
        <span class="meta-text">{{ result.meta.structure_price_basis === 'qfq' ? '前复权' : result.meta.structure_price_basis }}</span>
        <span class="meta-text">快照 {{ result.meta.snapshot_kind ?? '—' }}</span>
        <span class="meta-text mono">参数 {{ result.meta.chanvpa_params_hash ?? '—' }}</span>
      </div>
    </PanelCard>

    <div v-if="error" class="error-banner">
      <el-alert type="error" :closable="false" show-icon :title="error" />
    </div>

    <PanelCard title="结构与量价叠加"
               :subtitle="chartReady
                 ? `前复权 · ${chart?.meta.bars ?? 0} 根 · 量价标记 ${chart?.vpa.events.length ?? 0} 个${chart?.vpa.truncated ? '（已截断）' : ''}`
                 : '等待分析'">
      <StateBlock v-if="!chartReady" state="empty" compact
                  :message="chart?.reason || '暂无图表数据'" />
      <template v-else>
        <div class="chart-toolbar">
          <el-switch v-model="showMarkers" size="small" active-text="量价标记" />
          <span class="chart-hint">
            ▲ 需求/承接/止跌　▼ 供应/派发/止涨　圆点=缠论买卖点；结构与 K 线均为前复权
          </span>
          <span class="chart-hint">结构默认开启：笔 / 中枢 / 买卖点（可在工具箱内调整）</span>
        </div>
        <KlineChart :bars="chartBars" :chan="chartLayers"
                    :markers="showMarkers ? chartMarkers : []" chan-available
                    :default-chan="{ fx: true, bi: true, zs: true, signals: true }"
                    :height="420" advanced volume-unit="股" indicator-key="chanvpa"
                    :viewport-key="chartViewportKey" />
      </template>
    </PanelCard>
    <ChanVpaScoreSystemCard :score="result?.score_system ?? null" :loading="loading" />

    <PanelCard title="B2 信号" subtitle="只展示已确认结构；未确认与未过门槛的原样标注"
               :loading="loading">
      <StateBlock v-if="loading" state="loading" />
      <template v-else-if="result && result.signals.length">
        <div class="scroll-x">
          <table class="data-table">
            <thead>
              <tr>
                <th>确认日</th><th>评分</th><th>等级</th><th>可执行</th>
                <th>回撤</th><th>回调量比</th><th>RR</th><th>结构止损</th><th>硬门槛未通过原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="signal in result.signals" :key="signal.structure_state.signal_uid ?? signal.structure_state.observed_on">
                <td class="mono">{{ signal.structure_state.confirmed_on ?? '—' }}</td>
                <td class="mono">{{ formatNumber(signal.score_total, 1) }}</td>
                <td class="mono">{{ signal.grade ?? '—' }}</td>
                <td>
                  <el-tag :type="signal.executable ? 'success' : 'warning'" size="small">
                    {{ signal.executable ? '可执行' : '不可执行' }}
                  </el-tag>
                </td>
                <td class="mono">{{ formatRatioPercent(signal.pullback_pct) }}</td>
                <td class="mono">{{ formatNumber(signal.pullback_volume_ratio, 2) }}</td>
                <td class="mono">{{ formatNumber(signal.rr, 2) }}</td>
                <td class="mono">{{ formatPrice(signal.stop_price) }}</td>
                <td class="reason-cell">{{ signal.hard_gate.reasons.join('；') || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="selected" class="score-block">
          <div class="stat-grid">
            <StatCard label="缠论结构" :value="`${formatNumber(selected.score_parts.chan.score, 1)} / ${selected.score_parts.chan.max}`" />
            <StatCard label="VPA 量价" :value="`${formatNumber(selected.score_parts.vpa.score, 1)} / ${selected.score_parts.vpa.max}`" />
            <StatCard label="趋势环境" :value="`${formatNumber(selected.score_parts.trend.score, 1)} / ${selected.score_parts.trend.max}`" />
            <StatCard label="风险收益" :value="`${formatNumber(selected.score_parts.risk.score, 1)} / ${selected.score_parts.risk.max}`" />
          </div>
          <p class="note-line">
            完整度 {{ formatRatioPercent(selected.completeness) }}；综合
            <strong>{{ formatNumber(selected.score_total, 1) }}</strong>
            （{{ selected.grade ?? '无等级' }}）；数据缺口：{{ selected.data_gaps.join('；') || '无' }}
          </p>
        </div>
      </template>
      <template v-else-if="result">
        <div class="structure-summary">
          <p>
            <strong>当前结构：</strong>{{ structure?.trend ?? '未确定' }} ·
            {{ structure?.zs_count ?? 0 }} 个中枢 · {{ structure?.bi_count ?? 0 }} 笔；
            收盘位于{{ positionLabel }}
            <template v-if="structure?.last_zs">
              · 最近中枢 [{{ formatPrice(structure.last_zs.zd) }}, {{ formatPrice(structure.last_zs.zg) }}]
            </template>
          </p>
          <p><strong>窗口内信号：</strong>{{ signalCountText }}</p>
          <p class="note-line">
            没有已确认 B2，因此不生成买点、评分与策略回测；下方展示量价事件与历史基准率。
          </p>
        </div>
      </template>
    </PanelCard>

    <ChanVpaRankCard @select="selectSecurity" />

    <ChanVpaInsightPanels :insight="result?.insight ?? null" :loading="loading"
                          @retry="analyze" />

  </div>
</template>

<style scoped>
.chanvpa-page { display: grid; gap: 12px; }
.controls { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.window-control { display: flex; align-items: center; gap: 6px; }
.control-label, .control-unit { font-size: 12px; color: var(--text-muted); }
.window-hint { font-size: 12px; color: var(--text-muted); }
.meta-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 10px; }
.meta-text { font-size: 12px; color: var(--text-muted); }
.error-banner { margin-top: 2px; }
.scroll-x { overflow-x: auto; }
.data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.data-table th, .data-table td { padding: 6px 8px; border-bottom: 1px solid var(--border-color); text-align: left; }
.data-table th { color: var(--text-muted); font-weight: 500; white-space: nowrap; }
.reason-cell { max-width: 320px; color: var(--text-muted); }
.structure-summary p { margin: 4px 0; font-size: 13px; }
.chart-toolbar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 6px; }
.chart-hint { font-size: 12px; color: var(--text-muted); }
.score-block { margin-top: 10px; }
.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
@media (max-width: 1200px) { .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.note-line { margin: 8px 0 0; font-size: 12px; color: var(--text-muted); }
.mono { font-family: var(--font-mono); }
</style>
