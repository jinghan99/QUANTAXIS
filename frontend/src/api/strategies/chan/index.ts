/** 缠论结构接口。只读端点 + 用户自选写入（单文档、点击触发）。 */
import { post, remove, request } from '../../../shared/api/client'

/** 支持的级别：D/W/M 由日线向上聚合，60m 读 stock_min（仅 2026-09 起）。 */
export type ChanFreq = '60m' | 'D' | 'W' | 'M'

export const CHAN_FREQS: Array<{ value: ChanFreq; label: string; hint: string }> = [
  { value: '60m', label: '60 分钟', hint: 'stock_min，仅 2026-09 起' },
  { value: 'D', label: '日线', hint: 'stock_day，2020 起' },
  { value: 'W', label: '周线', hint: '由日线向上聚合' },
  { value: 'M', label: '月线', hint: '由日线向上聚合' },
]

export interface ChanBar {
  dt: string
  open: number
  high: number
  low: number
  close: number
  vol: number
}

export interface ChanFx {
  dt: string
  mark: 'G' | 'D'
  price: number
  strength: number
  grade: 'strong' | 'normal' | 'weak'
}

export interface ChanBi {
  sdt: string
  edt: string
  direction: number
  start: number
  end: number
  high: number
  low: number
  power: number
}

export interface ChanXd extends ChanBi {
  index: number
  gap: boolean
  unresolved: boolean
  broken_by_bi: boolean
  bi_count: number
}

export interface ChanZs {
  uid: string
  basis: string
  level: number
  sdt: string
  edt: string
  zg: number
  zd: number
  zz: number
  gg: number
  dd: number
  seg_cnt: number
}

export interface ChanSignal {
  uid: string
  type: string
  direction: number
  dt: string
  price_trigger: number
  price_invalidate: number
  strength: number
  grade: string
  /** 结构状态：pending/confirmed（后端 `Signal.status`）。 */
  status?: string
  /** 突破确认时间；回测/展示以它作为可知时间。 */
  dt_confirm?: string | null
}

export interface ChanChartSource {
  adjustment?: string
  snapshot_id?: string | null
  coverage?: string
  first_date?: string
  last_date?: string
  requested_start?: string
  requested_end?: string
  row_count?: number | null
}

export interface ChanChartMeta {
  schema_version: number
  symbol: string
  freq: string
  params_hash: string
  state: string
  notes: string[]
  bars: number
  /** 结构计算口径：raw / qfq；与 K 线复权口径一致才可叠加。 */
  adjustment?: string
  source?: ChanChartSource
}

export interface ChanChart {
  meta: ChanChartMeta
  bars: ChanBar[]
  fx: ChanFx[]
  bi: ChanBi[]
  xd: ChanXd[]
  zs: ChanZs[]
  trends: Array<{ kind: string; level: number; sdt: string; edt: string; zs_count: number }>
  signals: ChanSignal[]
  hist: number[]
}

export interface ChanTableRow {
  dt: string
  open: number
  high: number
  low: number
  close: number
  vol: number
  bi_dir: number
  bi_power: number
  zs_uid: string
  zs_zg: number | null
  zs_zd: number | null
  zs_pos: string
  signals: string[]
  state: string
}

export interface ChanTable {
  meta: {
    symbol: string
    freq: string
    params_hash: string
    state: string
    total: number
    offset: number
    limit: number
    schema_version: number
  }
  rows: ChanTableRow[]
}

export interface ChanQuery {
  symbol: string
  start: string
  end: string
  basis?: 'xd' | 'bi'
  freq?: ChanFreq
  /** 结构计算口径：默认 raw；qfq 读规范前复权快照。 */
  adjust?: 'raw' | 'qfq'
  /** 表格顺序：asc 最早在前（默认），desc 最新在前。 */
  order?: 'asc' | 'desc'
}

export function getChanChart(query: ChanQuery, signal?: AbortSignal): Promise<ChanChart> {
  return request<ChanChart>('/chan/chart', { ...query }, { timeoutMs: 30000, signal })
}

export function getChanTable(query: ChanQuery & { limit?: number; offset?: number }): Promise<ChanTable> {
  return request<ChanTable>('/chan/table', { ...query }, { timeoutMs: 30000 })
}

// ---------------------------------------------------------------------------
// 缠论洞察：事件、今日提醒、单股资金回测、后续涨跌概率（只读）
// ---------------------------------------------------------------------------
export interface ChanInsightEvent {
  event_id: string
  kind: string
  direction: 'bullish' | 'bearish'
  observed_on: string | null
  confirmed_on: string | null
  status: 'confirmed' | 'pending' | 'invalidated' | 'expired'
  signal_status?: string | null
  price_trigger: number
  price_invalidate: number
  strength: number
  grade: string
  evidence: Record<string, unknown>
}

export interface ChanInsightAlert {
  alert_id: string
  kind: string
  severity: 'critical' | 'warning' | 'info'
  direction: 'bullish' | 'bearish'
  observed_on: string | null
  message: string
  action?: string
  event_id?: string
  price_trigger?: number | null
  price_invalidate?: number | null
}

export interface ChanInsightAlerts {
  as_of: string | null
  is_today: boolean
  items: ChanInsightAlert[]
  summary: string
  notes: string[]
}

export interface ChanDistribution {
  status: string
  sample_size: number
  effective_sample?: number | null
  up_probability: number | null
  down_probability: number | null
  flat_probability: number | null
  up_interval_95: number[] | null
  mean_return: number | null
  median_return: number | null
  best_return?: number | null
  worst_return?: number | null
}

export interface ChanHorizonProbability {
  horizon: number
  basis: 'signal_type' | 'signal_direction' | 'base_rate'
  status: string
  sample_size: number
  effective_sample?: number | null
  up_probability: number | null
  down_probability: number | null
  flat_probability: number | null
  up_interval_95: number[] | null
  mean_return: number | null
  median_return: number | null
  base: ChanDistribution
  edge: number | null
  pooled?: {
    basis: string
    status: string
    sample_size: number
    up_probability: number | null
    down_probability: number | null
    flat_probability: number | null
    up_interval_95?: number[] | null
    edge: number | null
    method?: string
  } | null
}

export interface ChanInsightProbability {
  status: string
  as_of: string | null
  signal: {
    event_id: string
    kind: string
    direction: 'bullish' | 'bearish'
    observed_on: string
    confirmed_on: string
    price_trigger: number
    price_invalidate: number
    strength: number
    grade: string
  } | null
  horizons: Record<string, ChanHorizonProbability>
  method: string
  validation_status: string
  notes: string[]
}

export interface ChanBacktestTrade {
  security_id: string
  status: 'closed' | 'open'
  signal_uid: string
  signal_type: string
  signal_dt: string | null
  signal_confirm_dt: string | null
  entry_dt: string
  entry_price: number
  entry_shares: number
  entry_amount: number
  entry_fee: number
  exit_dt: string | null
  exit_price: number | null
  exit_shares: number
  exit_amount: number | null
  exit_fee: number | null
  exit_reason: string
  exit_stop_price?: number | null
  exit_peak_price?: number | null
  pnl: number | null
  return_pct: number | null
  holding_days: number | null
  holding_bars: number | null
  mark_price: number | null
  unrealized_pnl: number | null
}

export interface ChanInsightBacktest {
  status: string
  errors: string[]
  config: Record<string, unknown>
  metrics: {
    initial_equity?: number
    final_equity?: number
    total_return?: number
    annual_return?: number
    max_drawdown?: number
    trade_count?: number
    win_rate?: number
    profit_factor?: number | null
    exposure_ratio?: number
    avg_holding_days?: number
  } | null
  equity_curve: Array<{ date: string; equity: number }>
  trades: ChanBacktestTrade[]
  open_position: {
    security_id: string
    signal_uid: string
    entry_dt: string
    entry_price: number
    entry_shares: number
    entry_cost: number
    mark_price: number | null
    unrealized_pnl: number | null
    holding_days: number | null
  } | null
  benchmark: { total_return: number | null; max_drawdown: number | null }
  audit: {
    passed: boolean
    checks: Array<{ name: string; ok: boolean; expected: unknown; actual: unknown; detail: string }>
    issues: string[]
  }
}

export interface ChanInsight {
  status: string
  meta: {
    symbol: string
    freq: string
    basis: string
    params_hash: string
    start: string
    end: string
    history_start: string
    history_end: string
    history_bars: number
    window_bars: number
    as_of: string
    state: string
    notes: string[]
    generated_at: string
  }
  events: { items: ChanInsightEvent[]; count: number }
  alerts: ChanInsightAlerts
  backtest: ChanInsightBacktest
  probability: ChanInsightProbability
}

export interface ChanInsightQuery {
  symbol: string
  start: string
  end: string
  basis?: 'xd' | 'bi'
  history_start?: string
  stop_mode?: 'trailing' | 'signal' | 'none'
  trail_pct?: number
}

export function getChanInsight(
  query: ChanInsightQuery,
  signal?: AbortSignal,
): Promise<ChanInsight> {
  return request<ChanInsight>('/chan/insight', { ...query }, {
    timeoutMs: 60000,
    signal,
  })
}

// ---------------------------------------------------------------------------
// 逐根回放（R1/R2）：服务端按 as_of 逐步重算，PIT 由后端保证
// ---------------------------------------------------------------------------
export interface ChanReplayStep {
  as_of: string
  index: number
  probability: ChanInsightProbability
  structure?: { fx: number; bi: number; xd: number; zs: number }
  events: string[]
  equity: number | null
}

export interface ChanReplay {
  status: string
  meta: {
    symbol: string
    window: number
    requested_window: number
    start: string | null
    end: string | null
    bars: number
    observation_version: string
    pit: string
    note: string
    generated_at: string
  }
  events: ChanInsightEvent[]
  steps: ChanReplayStep[]
}

export function getChanReplay(
  query: ChanInsightQuery & { window?: number },
  signal?: AbortSignal,
): Promise<ChanReplay> {
  return request<ChanReplay>('/chan/replay', { ...query }, {
    timeoutMs: 90000,
    signal,
  })
}

// ---------------------------------------------------------------------------
// 信号榜（服务端解析股票池）
// ---------------------------------------------------------------------------
export interface ChanHotItem {
  security_id: string
  name: string
  signal_type: string
  direction: number
  dt: string
  dt_confirm: string
  price_trigger: number
  price_invalidate: number
  strength: number
  grade: string
  uid: string
  last_close: number
  last_dt: string
  bars: number
  state: string
}

export interface ChanHotMeta {
  schema_version: number
  as_of: string | null
  state: string
  scope: {
    kind: string
    days: number
    requested: number
    resolved: number
    bias?: string
  }
  covered: number
  failed: number
  failures?: string[]
  window: number
  basis: string
  params_hash: string
  elapsed_ms: number
  cache?: string
  notes: string[]
}

export interface ChanHot {
  status: string
  meta: ChanHotMeta
  items: ChanHotItem[]
}

export function getChanHot(
  params: { limit?: number; window?: number; basis?: 'xd' | 'bi' } = {},
  signal?: AbortSignal,
): Promise<ChanHot> {
  return request<ChanHot>('/chan/hot', { ...params }, { timeoutMs: 40000, signal })
}

// ---------------------------------------------------------------------------
// 自选关注（用户点击触发，单文档写入）
// ---------------------------------------------------------------------------
export interface ChanWatchItem {
  security_id: string
  name: string
  note: string
  source: string
  created_at: string
  updated_at: string
}

export interface ChanWatchlist {
  status: string
  count: number
  items: ChanWatchItem[]
}

export function getChanWatchlist(signal?: AbortSignal): Promise<ChanWatchlist> {
  return request<ChanWatchlist>('/chan/watchlist', undefined, { timeoutMs: 15000, signal })
}

export function addChanWatch(
  securityId: string, name = '', note = '',
): Promise<{ status: string; item: ChanWatchItem }> {
  return post('/chan/watchlist', { security_id: securityId, name, note }, { timeoutMs: 15000 })
}

export function removeChanWatch(securityId: string): Promise<{ status: string; removed: boolean }> {
  return remove(
    `/chan/watchlist?security_id=${encodeURIComponent(normalizeSecurityId(securityId))}`,
    { timeoutMs: 15000 },
  )
}

/** 把 ``SH:600000`` 归一化为 ``SH600000``（VPA/持仓接口都用冒号格式）。 */
export function normalizeSecurityId(raw: string): string {
  const text = (raw || '').trim().toUpperCase().replace(':', '')
  if (/^(SH|SZ|BJ)\d{6}$/.test(text)) return text
  if (/^\d{6}$/.test(text)) {
    if (text.startsWith('6')) return `SH${text}`
    if (text.startsWith('4') || text.startsWith('8')) return `BJ${text}`
    return `SZ${text}`
  }
  return text
}

// ---------------------------------------------------------------------------
// M5：全市场信号榜（只读，概率降序）
// ---------------------------------------------------------------------------
export interface ChanRankItem {
  security_id: string
  name?: string
  code?: string
  board?: 'buy' | 'watch' | 'reject'
  score?: number
  score_parts?: Record<string, number>
  signal_type: string
  direction: string
  observed_on: string
  confirmed_on: string
  price_trigger: number
  price_invalidate: number
  strength: number
  grade: string
  last_close: number
  stage?: string | null
  basis: string
  status: string
  sample_size: number
  up_probability: number | null
  down_probability: number | null
  flat_probability: number | null
  up_interval_95?: [number, number] | null
  mean_return?: number | null
  edge: number | null
  // V2.0 评分（四模型）
  model?: 'B1' | 'B2' | 'B3' | 'T4' | string
  trade_side?: 'left' | 'right' | string
  grade_v2?: 'S+' | 'S' | 'A' | 'B' | 'C' | 'D' | null
  completeness?: number | null
  risk_reward?: number | null
  hard_filter?: { passed: boolean; reasons: string[] }
  ret20?: number | null
  ret60?: number | null
  vs_ma60?: number | null
  from_high120?: number | null
}

export interface ChanRank {
  status: string
  meta: {
    as_of: string | null
    horizon: number
    window: number
    universe: number
    covered: number
    failed: number
    candidates: number
    corpus_signals: number
    elapsed_ms: number
    cache?: string
    offset?: number
    limit?: number
    notes?: string[]
    score_model?: string
    score_version?: string
    minute_data?: string
    minute_symbols?: number
    grade_bands?: string
    thresholds_v2?: { buy: number; watch: number }
  }
  items: ChanRankItem[]
}

export function getChanRank(
  params: { horizon?: number; window?: number; limit?: number; offset?: number; basis?: 'xd' | 'bi'; universe_limit?: number } = {},
  signal?: AbortSignal,
): Promise<ChanRank> {
  return request<ChanRank>('/chan/rank', { ...params }, { timeoutMs: 120000, signal })
}

// ---- 账户操作点（只读）：K 线叠加买/卖与持仓成本 ----

export interface ChanAccountOp {
  date: string
  side: 'buy' | 'sell'
  price: number
  quantity: number
  amount: number
  kind?: string
  note?: string
}

export interface ChanAccountHolding {
  security_id: string
  name: string
  quantity: number
  average_price: number | null
  last_price: number | null
  market_value: number | null
}

export interface ChanAccountOverlay {
  status: string
  meta: {
    source: 'real' | 'backtest'
    model: string
    account: string | null
    accounts: string[]
    security_id: string
    trading_day: string | null
    notes: string[]
  }
  holding: ChanAccountHolding | null
  items: ChanAccountOp[]
}

export function getChanAccountOps(
  params: { symbol: string; source?: 'real' | 'backtest'; account?: string; start?: string; end?: string },
  signal?: AbortSignal,
): Promise<ChanAccountOverlay> {
  return request<ChanAccountOverlay>('/chan/account-ops', { ...params }, { timeoutMs: 25000, signal })
}


// ---- 单股质量分（V2.0） ----

export interface ChanScorePart {
  score: number
  max: number
  status: 'available' | 'partial' | 'missing' | string
}

export interface ChanScoreCandidate {
  model: string
  side: 'left' | 'right' | string
  score: number
  grade: string | null
  completeness: number
  risk_reward: number | null
  parts: Record<string, ChanScorePart>
  hard_filter: { passed: boolean; reasons: string[] }
  signal_type: string
  signal_status?: string | null
  confirmed_on: string
  observed_on: string
  scored_as_of?: string | null
  trend?: {
    ret20: number | null
    ret60: number | null
    vs_ma60: number | null
    from_high120: number | null
  }
  price_trigger: number
  price_invalidate: number
  strength: number
}

export interface ChanScore {
  status: string
  meta: {
    symbol: string | null
    basis: string
    as_of: string | null
    params_hash: string
    minute_data: string
    score_basis?: string
    trend: {
      ret20: number | null
      ret60: number | null
      vs_ma60: number | null
      from_high120: number | null
    }
    notes: string[]
  }
  primary: ChanScoreCandidate | null
  alternatives: Array<{
    model: string
    side: string
    score: number
    grade: string | null
    signal_type: string
    signal_status?: string | null
    confirmed_on: string
    filtered?: boolean
  }>
}

export function getChanScore(
  params: { symbol: string; start?: string; end?: string; basis?: 'xd' | 'bi'; history_start?: string },
  signal?: AbortSignal,
): Promise<ChanScore> {
  return request<ChanScore>('/chan/score', { ...params }, { timeoutMs: 60000, signal })
}


export interface ChanCoverage {
  status: string
  symbol: string
  market: string
  code: string
  daily: { first: string | null; last: string | null; count: number }
  minute60: { first: string | null; last: string | null; count: number } | Record<string, never>
}

export function getChanCoverage(
  params: { symbol: string },
  signal?: AbortSignal,
): Promise<ChanCoverage> {
  return request<ChanCoverage>('/chan/coverage', { ...params }, { timeoutMs: 25000, signal })
}
