<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import PanelCard from '../../shared/components/PanelCard.vue'
import LiveQuoteStrip from '../../components/market/LiveQuoteStrip.vue'
import { getMarketOverview, type MarketBreadth, type MarketStockRow, type TrendBoardKind } from '../../api/market'
import TrendRankingPanel from '../../components/market/TrendRankingPanel.vue'
import {
  getHotSecurities, recordSecurityView,
  type VpaHotResponse, type VpaHotSecurity,
} from '../../api/strategies/vpa'
import { useAsync } from '../../shared/composables/useAsync'
import { changeClass, formatCompact, formatDateTime, formatNumber } from '../../shared/utils/format'

const router = useRouter()
const route = useRoute()
const board = ref('all')
const mode = ref<'market' | 'hot' | 'trend'>('market')
const trendKind = ref<TrendBoardKind>('long_60')
const hot = ref<VpaHotResponse | null>(null)
const hotLoading = ref(false)
const hotError = ref<string | null>(null)
const sort = ref('change_pct')
const order = ref<'asc' | 'desc'>('desc')
const page = ref(1)
const pageSize = ref(20)

const boards = [
  { value: 'all', label: '全部股票' },
  { value: 'sh', label: '上证A股' },
  { value: 'sz', label: '深证A股' },
  { value: 'bj', label: '京证A股' },
  { value: 'cyb', label: '创业板' },
  { value: 'kcb', label: '科创板' },
]

const overview = useAsync<MarketBreadth>(signal => getMarketOverview({
  board: board.value, sort: sort.value, order: order.value,
  limit: pageSize.value, offset: (page.value - 1) * pageSize.value,
}, signal))

const data = computed(() => overview.data.value)
const rows = computed(() => data.value?.stocks.items ?? [])
const total = computed(() => data.value?.stocks.total ?? 0)
const distributionMax = computed(() =>
  Math.max(1, ...(data.value?.distribution ?? []).map(item => item.count)))

const gaugeScore = computed(() => data.value?.rating.score ?? 0)
const indexAsOf = computed(() => {
  const dates = (data.value?.indices ?? []).map(card => card.date).filter(Boolean) as string[]
  return dates.length ? dates.sort().at(-1) ?? null : null
})
const gaugeCircumference = 2 * Math.PI * 52
const gaugeDash = computed(() => gaugeCircumference * Math.min(1, Math.max(0, gaugeScore.value / 10)))
const gaugeColor = computed(() => gaugeScore.value >= 6 ? 'var(--color-up)'
  : gaugeScore.value >= 4 ? 'var(--color-warning)' : 'var(--color-down)')

function reload(): void {
  void overview.run()
}

function setBoard(value: string): void {
  const changed = board.value !== value
  board.value = value
  if (changed) page.value = 1
  if (mode.value !== 'trend') mode.value = 'market'
}

async function loadHot(): Promise<void> {
  hotLoading.value = true
  hotError.value = null
  try {
    hot.value = await getHotSecurities(30, 90)
  } catch (cause) {
    hotError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    hotLoading.value = false
  }
}

function setMode(value: 'market' | 'hot' | 'trend'): void {
  if (value === 'trend' && mode.value === 'trend') {
    mode.value = 'market'
    return
  }
  mode.value = value
  if (value === 'hot' && !hot.value) void loadHot()
}

const panelTitle = computed(() => mode.value === 'hot' ? '自热股票'
  : mode.value === 'trend' ? '趋势榜' : '个股行情')
const panelSubtitle = computed(() => mode.value === 'hot'
  ? '近 90 天持仓与查看记录 · 研究快捷入口，不是选股推荐'
  : mode.value === 'trend'
    ? (trendKind.value === 'long_60'
      ? '60 日中期趋势 · 三因子排序 · 不是买入信号'
      : '20 日短周期启动 · 换手更快、回撤风险更高')
    : `${formatNumber(total.value, 0)} 只 · ${data.value?.as_of ?? '—'}`)

function toggleSort(field: string): void {
  if (sort.value === field) {
    order.value = order.value === 'desc' ? 'asc' : 'desc'
  } else {
    sort.value = field
    order.value = 'desc'
  }
  page.value = 1
}

function sortLabel(field: string): string {
  if (sort.value !== field) return ''
  return order.value === 'desc' ? '↓' : '↑'
}

function onPage(value: number): void {
  page.value = value
}

function recordView(securityId: string): void {
  void recordSecurityView(securityId).catch(() => { /* view history must not block navigation */ })
}

function openKline(row: MarketStockRow): void {
  recordView(row.security_id)
  void router.push({ path: '/market/kline', query: { security: row.security_id } })
}

function openHot(row: VpaHotSecurity): void {
  recordView(row.security_id)
  void router.push({ path: '/market/kline', query: { security: row.security_id } })
}

function pctText(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function signed(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${value > 0 ? '+' : ''}${formatNumber(value, digits)}`
}

function barHeight(count: number): string {
  return `${Math.max(2, Math.round(count / distributionMax.value * 100))}%`
}

function bucketTone(key: string): string {
  if (key === 'limit_up' || key.startsWith('p')) return 'var(--color-up)'
  if (key === 'limit_down' || key.startsWith('m')) return 'var(--color-down)'
  return 'var(--text-muted)'
}

function sparkPoints(bars: Array<{ close: number }>): string {
  if (bars.length < 2) return ''
  const width = 220
  const height = 52
  const pad = 3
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

watch([board, sort, order], () => { if (mode.value === 'market') reload() })
watch(page, () => { if (mode.value === 'market') reload() })
onMounted(() => {
  const requested = String(route.query.security ?? '')
  if (/^(SH|SZ|BJ):[0-9]{6}$/.test(requested)) {
    void router.replace({ path: '/market/kline', query: { security: requested } })
    return
  }
  reload()
})
</script>

<template>
  <div class="page market-overview">
    <div class="market-head">
      <div class="head-accent" />
      <div class="head-main">
        <span class="eyebrow">A-SHARE MARKET</span>
        <h1>A股市场</h1>
        <p class="muted">
          <template v-if="data">
            数据截至 <strong class="mono">{{ data.as_of }}</strong>
            · 覆盖 {{ formatNumber(data.coverage.bars, 0) }}/{{ formatNumber(data.coverage.stock_list, 0) }}
            （{{ formatNumber(data.coverage.ratio * 100, 1) }}%）
          </template>
          <template v-else>全市场涨跌分布、板块温度与个股概览</template>
        </p>
      </div>
      <div class="head-actions">
        <el-button size="small" @click="router.push('/market/kline')">K 线详情</el-button>
        <el-button size="small" type="primary" :loading="overview.loading.value" @click="reload">刷新</el-button>
      </div>
    </div>

    <el-alert v-if="data?.fallback_reason" type="warning" :closable="false" show-icon
              :title="data.fallback_reason" class="fallback-alert" />
    <el-alert v-if="data?.coverage.status === 'partial'" type="error" :closable="false" show-icon
              :title="`当前概览仅覆盖 ${formatNumber(data.coverage.ratio * 100, 1)}% 股票清单，结果不完整。`"
              class="fallback-alert" />

    <div v-if="overview.error.value && !data" class="state-wrap">
      <el-empty :description="overview.error.value">
        <el-button type="primary" @click="reload">重试</el-button>
      </el-empty>
    </div>

    <template v-else>
      <section class="overview-grid">
        <div class="panel breadth-panel">
          <div class="breadth-side">
            <div class="mini-block">
              <div class="mini-title"><span class="dot up" />涨跌分布</div>
              <div class="mini-values">
                <span class="up">上涨 {{ formatNumber(data?.universe.up, 0) }}</span>
                <span class="down">下跌 {{ formatNumber(data?.universe.down, 0) }}</span>
              </div>
            </div>
            <div class="mini-block">
              <div class="mini-title"><span class="dot up" />涨跌停</div>
              <div class="mini-values">
                <span class="up">涨停 {{ formatNumber(data?.universe.limit_up, 0) }}</span>
                <span class="down">跌停 {{ formatNumber(data?.universe.limit_down, 0) }}</span>
              </div>
            </div>
            <div class="mini-block">
              <div class="mini-title"><span class="dot info" />昨日涨停今日收益</div>
              <div class="mini-values">
                <span :class="changeClass(data?.yesterday_limit_up.average_change_pct)">
                  平均 {{ pctText(data?.yesterday_limit_up.average_change_pct) }}
                </span>
                <span class="muted">样本 {{ formatNumber(data?.yesterday_limit_up.sample, 0) }}</span>
              </div>
            </div>
          </div>

          <div class="distribution">
            <div class="distribution-title">
              <span>涨跌幅分布</span>
              <span class="muted mono">中位数 {{ pctText(data?.universe.median_change_pct) }}</span>
            </div>
            <div class="bars">
              <div v-for="item in data?.distribution ?? []" :key="item.key" class="bar-column">
                <span class="bar-count mono">{{ formatNumber(item.count, 0) }}</span>
                <div class="bar-track">
                  <div class="bar-fill" :style="{ height: barHeight(item.count), background: bucketTone(item.key) }" />
                </div>
                <span class="bar-label">{{ item.label }}</span>
              </div>
            </div>
          </div>
        </div>

        <div class="panel rating-panel">
          <div class="rating-head">
            <div>
              <span class="eyebrow">MARKET RATING</span>
              <h3>大盘评级</h3>
            </div>
            <span class="muted mono">{{ data?.as_of }}</span>
          </div>
          <div class="gauge-wrap">
            <svg viewBox="0 0 120 120" class="gauge" role="img" :aria-label="`大盘评级 ${gaugeScore} 分`">
              <circle cx="60" cy="60" r="52" fill="none" stroke="var(--bg-raised)" stroke-width="10" />
              <circle cx="60" cy="60" r="52" fill="none" :stroke="gaugeColor" stroke-width="10"
                      stroke-linecap="round" :stroke-dasharray="`${gaugeDash} ${gaugeCircumference}`"
                      transform="rotate(-90 60 60)" />
              <text x="60" y="57" text-anchor="middle" class="gauge-score">{{ gaugeScore.toFixed(1) }}</text>
              <text x="60" y="76" text-anchor="middle" class="gauge-unit">分</text>
            </svg>
          </div>
          <el-tag size="small" type="primary" effect="plain">投资建议</el-tag>
          <p class="advice">{{ data?.rating.advice || '—' }}</p>
          <p class="muted rating-inputs">
            上涨占比 {{ formatNumber((data?.rating.inputs.up_ratio ?? 0) * 100, 1) }}%
            · 涨停 {{ data?.rating.inputs.limit_up ?? 0 }}
            · 跌停 {{ data?.rating.inputs.limit_down ?? 0 }}
          </p>
        </div>
      </section>

      <LiveQuoteStrip :indices="['sh', 'sz', 'cyb', 'kcb', 'bj50']" />
      <section class="index-grid">
        <div v-for="card in data?.indices ?? []" :key="card.key" class="index-card panel">
          <div class="index-head">
            <div>
              <span class="index-label">{{ card.label }}</span>
              <span class="muted mono index-code">{{ card.symbol }}</span>
            </div>
            <span v-if="card.available" class="muted mono index-date">{{ card.date }}</span>
          </div>
          <div v-if="card.available" class="index-body">
            <div class="index-quote">
              <span class="metric metric-lg">{{ formatNumber(card.close, 2) }}</span>
              <span :class="changeClass(card.change_pct)">{{ signed(card.change_pct) }}%</span>
              <span :class="changeClass(card.change_pct)">{{ signed(card.change) }}</span>
            </div>
            <svg viewBox="0 0 220 52" class="sparkline" preserveAspectRatio="none">
              <polyline :points="sparkPoints(card.bars)" fill="none"
                        :stroke="changeClass(card.change_pct) === 'down' ? 'var(--color-down)' : 'var(--color-up)'"
                        stroke-width="1.6" />
            </svg>
            <span class="muted index-span">近 {{ card.bars.length }} 个交易日</span>
          </div>
          <div v-else class="index-empty muted">指数数据未采集</div>
        </div>
        <div v-if="!data?.indices.length" class="index-empty panel muted">指数数据未采集</div>
      </section>

      <p v-if="indexAsOf" class="muted index-source">
        指数日线历史来自 Alpha300、增量来自 TDX，最新 {{ indexAsOf }}；个股行情截至 {{ data?.as_of }}。
        两者日期不同，不混合作同期比较。
      </p>

      <PanelCard :title="panelTitle" :subtitle="panelSubtitle" flush>
        <template #extra>
          <span v-if="mode === 'hot'" class="muted mono">按热度分排序</span>
          <span v-else-if="mode === 'trend'" class="muted mono">按趋势分排序</span>
          <span v-else class="muted mono">按{{ sort === 'change_pct' ? '涨跌幅' : sort === 'amount' ? '成交额' : sort === 'price' ? '现价' : '代码' }}排序</span>
        </template>

        <div class="board-tabs">
          <button v-for="item in boards" :key="item.value" type="button"
                  class="board-tab" :class="{ active: mode !== 'hot' && board === item.value }"
                  @click="setBoard(item.value)">{{ item.label }}</button>
          <button type="button" class="board-tab" :class="{ active: mode === 'hot' }"
                  @click="setMode('hot')">自热股票</button>
          <button type="button" class="board-tab" :class="{ active: mode === 'trend' }"
                  @click="setMode('trend')">趋势榜</button>
        </div>

        <div v-if="mode === 'trend'" class="trend-switch">
          <el-radio-group v-model="trendKind" size="small">
            <el-radio-button value="long_60">中期趋势（60 日）</el-radio-button>
            <el-radio-button value="launch_20">趋势启动（20 日）</el-radio-button>
          </el-radio-group>
        </div>

        <TrendRankingPanel v-if="mode === 'trend'" :board-kind="trendKind" :board="board" />

        <div v-else-if="mode === 'market'" class="scroll-x">
          <table class="quant-table stock-table">
            <thead>
              <tr>
                <th class="rank-col">序号</th>
                <th>代码</th>
                <th>名称</th>
                <th class="right sortable" @click="toggleSort('price')">现价 {{ sortLabel('price') }}</th>
                <th class="right sortable" @click="toggleSort('change_pct')">涨跌幅 {{ sortLabel('change_pct') }}</th>
                <th class="right">涨跌</th>
                <th class="right">涨速</th>
                <th class="right">换手</th>
                <th class="right">量比</th>
                <th class="right">振幅</th>
                <th class="right sortable" @click="toggleSort('amount')">成交额 {{ sortLabel('amount') }}</th>
                <th class="right">流通股</th>
                <th class="right">流通市值</th>
                <th class="right">市盈率</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.security_id" class="stock-row" @click="openKline(row)">
                <td class="mono muted">{{ row.rank }}</td>
                <td class="mono code-cell">{{ row.code }}</td>
                <td class="name-cell">
                  {{ row.name || '—' }}
                  <span v-if="row.suspended" class="suspend-tag">停牌</span>
                </td>
                <td class="mono right">{{ formatNumber(row.price, 2) }}</td>
                <td class="mono right" :class="changeClass(row.change_pct)">{{ pctText(row.change_pct) }}</td>
                <td class="mono right" :class="changeClass(row.change)">{{ signed(row.change) }}</td>
                <td class="mono right muted">—</td>
                <td class="mono right muted">—</td>
                <td class="mono right muted">—</td>
                <td class="mono right">{{ formatNumber(row.amplitude, 2) }}%</td>
                <td class="mono right">{{ formatCompact(row.amount) }}</td>
                <td class="mono right muted">—</td>
                <td class="mono right muted">—</td>
                <td class="mono right muted">—</td>
              </tr>
              <tr v-if="!rows.length">
                <td colspan="14" class="empty-cell muted">
                  {{ overview.loading.value ? '加载中…' : '当前板块暂无行情数据' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-else class="scroll-x">
          <table class="quant-table stock-table">
            <thead>
              <tr><th class="rank-col">#</th><th>代码</th><th>名称</th><th class="right">热度分</th>
                <th class="right">近90天持仓操作</th><th class="right">查看次数</th>
                <th>最近活动</th><th class="right">最新收盘</th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, index) in hot?.items ?? []" :key="row.security_id"
                  class="stock-row" @click="openHot(row)">
                <td class="mono muted">{{ index + 1 }}</td>
                <td class="mono code-cell">{{ row.security_id.split(':')[1] }}</td>
                <td class="name-cell">{{ row.name || '—' }}</td>
                <td class="mono right">{{ formatNumber(row.score, 2) }}</td>
                <td class="mono right">{{ row.position_operations }}</td>
                <td class="mono right">{{ row.views }}</td>
                <td class="mono muted">{{ formatDateTime(row.last_activity_at) }}</td>
                <td class="mono right">{{ formatNumber(row.latest_close, 2) }}</td>
              </tr>
              <tr v-if="hotLoading">
                <td colspan="8" class="empty-cell muted">加载自热股票…</td>
              </tr>
              <tr v-else-if="hotError">
                <td colspan="8" class="empty-cell muted">{{ hotError }}</td>
              </tr>
              <tr v-else-if="!hot?.items?.length">
                <td colspan="8" class="empty-cell muted">近 90 天暂无持仓或查看记录。</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="mode === 'market'" class="table-foot">
          <span class="muted footnote">
            涨速 / 换手 / 量比 / 流通股 / 流通市值 / 市盈率暂未采集，显示 —。
            点击任意行进入 K 线详情。
          </span>
          <el-pagination background size="small" :current-page="page" :page-size="pageSize"
                         :total="total" layout="prev, pager, next" @current-change="onPage" />
        </div>
        <p v-else-if="mode === 'hot'" class="muted footnote">
          自热股票复用 VPA 同一份近 90 天持仓/查看记录；点击任意股票会写入查看记录并进入 K 线。热度不是选股推荐。
        </p>
      </PanelCard>
    </template>
  </div>
</template>

<style scoped>
.market-overview {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.market-head {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex-wrap: wrap;
}

.head-accent {
  width: 4px;
  height: 46px;
  border-radius: 2px;
  background: var(--color-up);
}

.head-main {
  flex: 1;
  min-width: 240px;
}

.head-main h1 {
  margin: 2px 0 4px;
  font-size: 24px;
  letter-spacing: 0.02em;
}

.head-main p {
  margin: 0;
  font-size: 12px;
}

.head-actions {
  display: flex;
  gap: var(--space-2);
}

.fallback-alert {
  margin: 0;
}

.state-wrap {
  padding: 48px 0;
}

.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 2.05fr) minmax(280px, 1fr);
  gap: var(--space-4);
}

.breadth-panel {
  display: grid;
  grid-template-columns: 190px minmax(0, 1fr);
  gap: var(--space-4);
  padding: var(--space-4);
  min-height: 300px;
}

.breadth-side {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: var(--space-4);
  border-right: 1px solid var(--border-color);
  padding-right: var(--space-4);
}

.mini-block {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mini-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-secondary);
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-muted);
}

.dot.up { background: var(--color-up); }
.dot.info { background: var(--color-info); }

.mini-values {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-family: var(--font-mono);
  font-size: 13px;
}

.distribution {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.distribution-title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--text-secondary);
}

.bars {
  flex: 1;
  display: flex;
  align-items: flex-end;
  gap: 6px;
  min-height: 210px;
  padding-top: 18px;
}

.bar-column {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  height: 100%;
  justify-content: flex-end;
}

.bar-count {
  font-size: 10px;
  color: var(--text-secondary);
  min-height: 14px;
}

.bar-track {
  flex: 1;
  width: 100%;
  max-width: 34px;
  display: flex;
  align-items: flex-end;
}

.bar-fill {
  width: 100%;
  border-radius: 2px 2px 0 0;
  min-height: 2px;
  transition: height 0.25s ease;
  opacity: 0.9;
}

.bar-label {
  font-size: 10px;
  color: var(--text-muted);
  white-space: nowrap;
}

.rating-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: var(--space-4);
}

.rating-head {
  width: 100%;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.rating-head h3 {
  margin: 2px 0 0;
  font-size: 16px;
}

.gauge-wrap {
  padding: 4px 0;
}

.gauge {
  width: 190px;
  height: 190px;
}

.gauge-score {
  fill: var(--text-primary);
  font-family: var(--font-mono);
  font-size: 26px;
  font-weight: 700;
}

.gauge-unit {
  fill: var(--text-muted);
  font-size: 11px;
}

.advice {
  margin: 0;
  text-align: center;
  font-size: 14px;
  color: var(--text-primary);
}

.rating-inputs {
  margin: 0;
  text-align: center;
  font-size: 11px;
}

.index-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}

.index-card {
  padding: var(--space-3) var(--space-4);
  min-width: 0;
}

.index-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.index-head > div {
  display: flex;
  align-items: baseline;
  gap: 6px;
  min-width: 0;
}

.index-label {
  font-size: 13px;
  color: var(--text-primary);
  font-weight: 600;
}

.index-code,
.index-date {
  font-size: 10px;
  white-space: nowrap;
}

.index-source {
  margin: -6px 0 0;
  font-size: 11px;
}

.index-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
}

.index-quote {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  font-family: var(--font-mono);
  font-size: 12px;
}

.sparkline {
  width: 100%;
  height: 54px;
  display: block;
}

.index-span {
  font-size: 10px;
}

.index-empty {
  min-height: 110px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
}

.board-tabs {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
  padding: 10px 16px;
  border-bottom: 1px solid var(--border-color);
}

.board-tab {
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: all var(--transition);
}

.board-tab:hover {
  color: var(--text-primary);
  background: var(--bg-surface);
}

.board-tab.active {
  color: var(--color-up);
  border-color: var(--color-up);
  background: var(--color-up-soft);
}

.trend-switch {
  display: flex;
  align-items: center;
  padding: 10px 16px 0;
}

.stock-table th.sortable {
  cursor: pointer;
  user-select: none;
}

.stock-table th.sortable:hover {
  color: var(--color-primary);
}

.rank-col {
  width: 56px;
}

.stock-row {
  cursor: pointer;
}

.code-cell {
  color: var(--color-info);
}

.name-cell {
  white-space: nowrap;
}

.suspend-tag {
  margin-left: 6px;
  padding: 0 5px;
  border: 1px solid var(--border-color);
  border-radius: 3px;
  font-size: 10px;
  color: var(--text-muted);
}

.empty-cell {
  text-align: center;
  padding: 32px 0;
}

.table-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 16px;
  border-top: 1px solid var(--border-color);
}

.footnote {
  font-size: 11px;
}

@media (max-width: 1200px) {
  .overview-grid,
  .index-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .breadth-panel {
    grid-template-columns: 170px minmax(0, 1fr);
  }
}

@media (max-width: 860px) {
  .overview-grid,
  .index-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .breadth-panel {
    grid-template-columns: minmax(0, 1fr);
  }

  .breadth-side {
    border-right: 0;
    border-bottom: 1px solid var(--border-color);
    padding-right: 0;
    padding-bottom: var(--space-3);
    flex-direction: row;
    flex-wrap: wrap;
  }

  .bars {
    min-height: 170px;
  }
}
</style>
