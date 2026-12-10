import { request } from '../../shared/api/client'

export interface MarketOverview {
  counts: {
    stock_list: number
    stock_day: number
    stock_day_qfq: number
    market_data_tasks: number
  }
  counts_estimated: string[]
  reference_dates: Record<'SH' | 'SZ' | 'BJ', { security: string | null; date: string | null }>
  reference_method: string
  units: Record<string, string>
}

export interface Security {
  security_id: string
  market: string
  code: string
  name: string | null
}

export interface SecuritySearch {
  securities: Security[]
  count: number
  query: string
  limit: number
}

export interface Bar {
  date: string
  open: number
  high: number
  low: number
  close: number
  vol: number
  amount: number
  adj?: number
}

export type KlineFreq = 'day' | '60min' | '30min' | '15min' | '5min' | '1min'

export interface KlineResponse {
  security: string
  freq?: KlineFreq
  market: string
  code: string
  adjustment: 'raw' | 'qfq'
  snapshot_id: string | null
  anchor: string | null
  snapshot_coverage: { start: string; end: string } | null
  coverage: 'raw' | 'full' | 'partial'
  start: string
  end: string
  rows: number
  first_date: string | null
  last_date: string | null
  truncated: boolean
  limit: number
  bars: Bar[]
  units: Record<string, string>
}

export interface MarketIndexCard {
  key: string
  label: string
  symbol: string
  available: boolean
  date?: string
  close?: number
  change?: number | null
  change_pct?: number | null
  bars: Array<{ date: string; close: number }>
}

export interface MarketStockRow {
  rank: number
  security_id: string
  market: string
  code: string
  name: string
  price: number | null
  change: number | null
  change_pct: number | null
  amplitude: number | null
  amount: number
  vol: number
  board: string
  limit_up: boolean
  limit_down: boolean
  suspended?: boolean
  speed: number | null
  turnover: number | null
  volume_ratio: number | null
  float_shares: number | null
  float_mv: number | null
  pe: number | null
}

export interface MarketBreadth {
  as_of: string
  previous_date: string | null
  latest_collected: { date: string; bars: number; ratio: number }
  coverage: { stock_list: number; bars: number; ratio: number; status: 'complete' | 'partial' }
  fallback_reason: string | null
  universe: {
    total: number
    up: number
    down: number
    flat: number
    limit_up: number
    limit_down: number
    with_previous: number
    median_change_pct: number
  }
  distribution: Array<{ key: string; label: string; count: number }>
  yesterday_limit_up: {
    count: number
    sample: number
    average_change_pct: number | null
    up: number
    down: number
  }
  rating: {
    score: number
    advice: string
    inputs: { up_ratio: number; median_change_pct: number; limit_up: number; limit_down: number }
  }
  indices: MarketIndexCard[]
  stocks: {
    items: MarketStockRow[]
    total: number
    limit: number
    offset: number
    board: string
    sort: string
    order: string
  }
  unavailable: Array<{ field: string; label: string; reason: string }>
  methodology: string[]
  units: Record<string, string>
}

export interface MarketOverviewParams {
  board?: string
  sort?: string
  order?: 'asc' | 'desc'
  limit?: number
  offset?: number
}

export type TrendBoardKind = 'long_60' | 'launch_20'

export interface TrendFactors {
  slope_annual: number | null
  slope_annual_raw?: number | null
  r2: number | null
  er: number | null
  ma_score: number | null
  f1: number | null
  f2: number | null
  f3: number | null
  f1_rank?: number | null
  f2_rank?: number | null
}

export interface TrendRankingRow {
  rank: number
  security_id: string
  market: string
  code: string
  name: string
  board: string
  trend_score: number
  raw_score: number
  ema3_score: number | null
  strong: boolean
  in_strong_list: boolean
  strong_entry: boolean
  close: number | null
  amount20: number | null
  ma5: number | null
  ma10: number | null
  ma20: number | null
  ma60: number | null
  suspended_days: number
  gap_days: number
  one_word_days: number
  tags: string[]
  factors: TrendFactors
}

export interface TrendRankingResponse {
  as_of: string
  computed_at: string | null
  run_id: string | null
  status: 'completed' | 'partial' | 'failed'
  stale: boolean
  latest_data_date: string | null
  board_kind: TrendBoardKind
  label: string
  window: number
  min_bars: number
  snapshot_id: string | null
  params: Record<string, unknown>
  universe: {
    stock_list: number | null
    market_stock_list: number | null
    eligible: number | null
    scored: number | null
    strong: number | null
    excluded: Record<string, number>
    excluded_labels: Record<string, string>
  }
  history: {
    ema_days?: number
    hysteresis_available?: boolean
    previous_as_of?: string | null
  }
  ranking: {
    total: number
    limit: number
    offset: number
    items: TrendRankingRow[]
  }
  methodology: string[]
  warning: string
  units: Record<string, string>
}

export interface TrendRankingParams {
  board_kind?: TrendBoardKind
  board?: string
  limit?: number
  offset?: number
  min_score?: number
  strong_only?: boolean
}

export function getTrendRanking(
  params: TrendRankingParams = {},
  signal?: AbortSignal,
): Promise<TrendRankingResponse> {
  return request<TrendRankingResponse>('/desk/trend-ranking',
    params as Record<string, string | number | boolean | null | undefined>,
    { signal, timeoutMs: 30000 })
}

export function getMarketOverview(
  params: MarketOverviewParams = {},
  signal?: AbortSignal,
): Promise<MarketBreadth> {
  return request<MarketBreadth>('/desk/market-overview',
    params as Record<string, string | number | boolean | null | undefined>,
    { signal, timeoutMs: 30000 })
}

export type BoardTypeFilter = 'all' | 'industry' | 'concept'
export type BoardSortField = 'net_inflow' | 'pct_change' | 'amount' | 'score' | 'members' | 'streak' | 'name'

export interface BoardRow {
  board_id: string
  board_name: string
  board_type: 'industry' | 'concept'
  board_code: string
  member_count: number
  members_status: 'available' | 'unavailable'
  pct_change: number | null
  net_inflow: number | null
  net_inflow_ratio_pct: number | null
  amount: number | null
  flow_score: number | null
  flow_status: 'available' | 'unavailable'
  trade_date: string | null
  trade_date_source: string | null
  coverage_ratio: number | null
  provider: string | null
  source_quality: string | null
  streak: number | null
  streak_status: 'available' | 'repeated' | 'unavailable'
}

export interface BoardFreshness {
  expected_as_of: string
  is_fresh: boolean
  today: string
  is_trading_day: boolean
  checked_at: string
  schedule: string
  calendar_max_date: string
}

export interface BoardSnapshot {
  as_of_date: string
  source: string
  observed_at: string | null
  run_id: string | null
  source_quality: string | null
  latest_as_of_date: string | null
  is_latest: boolean
  flow_run_id: string | null
  flow_as_of_date: string | null
  flow_source_quality: string | null
  flow_available: boolean
  freshness: BoardFreshness | null
}

export interface BoardListResponse {
  as_of_date: string
  observed_at: string | null
  dates: string[]
  snapshot: BoardSnapshot & {
    defined_boards: number
    industry_boards: number
    concept_boards: number
    with_members: number
    with_flow: number
    stats: {
      advancing: number
      declining: number
      flat: number
      without_flow: number
      without_members: number
      repeated_streak: number
    }
  }
  items: BoardRow[]
  total: number
  limit: number
  offset: number
  units: Record<string, string>
  notes: string[]
}

export interface BoardListParams {
  boardType?: BoardTypeFilter
  asOfDate?: string
  query?: string
  sort?: BoardSortField
  order?: 'asc' | 'desc'
  limit?: number
  offset?: number
  hasFlow?: boolean
  hasMembers?: boolean
}

export interface BoardMemberRow {
  security_id: string
  market: string
  code: string
  name: string | null
  quote: {
    date: string | null
    close: number | null
    change_pct: number | null
    amount: number | null
    suspended: boolean
    source: string | null
  } | null
  industry: { board_id: string; board_name: string } | null
}

export interface BoardDetail {
  board_id: string
  board_name: string
  board_type: 'industry' | 'concept'
  board_code: string
  source: string | null
  member_count: number
  members_status: 'available' | 'unavailable'
  members_source_quality: string | null
  pct_change: number | null
  net_inflow: number | null
  net_inflow_ratio_pct: number | null
  amount: number | null
  flow_score: number | null
  flow_status: 'available' | 'unavailable'
  trade_date: string | null
  trade_date_source: string | null
  coverage_ratio: number | null
  provider: string | null
  source_quality: string | null
}

export interface BoardMembersResponse {
  board: BoardDetail
  as_of_date: string
  snapshot: BoardSnapshot & { dates: string[] }
  members_status: 'available' | 'unavailable'
  items: BoardMemberRow[]
  total: number
  limit: number
  offset: number
  notes: string[]
}

export interface BoardMembersParams {
  boardId?: string
  boardCode?: string
  asOfDate?: string
  query?: string
  limit?: number
  offset?: number
  sort?: 'code' | 'change_pct' | 'close' | 'amount'
  order?: 'asc' | 'desc'
}

export function getBoards(
  params: BoardListParams = {},
  signal?: AbortSignal,
): Promise<BoardListResponse> {
  return request<BoardListResponse>('/desk/boards', {
    board_type: params.boardType ?? 'all',
    as_of_date: params.asOfDate ?? '',
    query: params.query ?? '',
    sort: params.sort ?? 'net_inflow',
    order: params.order ?? 'desc',
    limit: params.limit ?? 50,
    offset: params.offset ?? 0,
    has_flow: params.hasFlow ? '1' : '',
    has_members: params.hasMembers ? '1' : '',
  }, { signal, timeoutMs: 30000 })
}

export function getBoardMembers(
  params: BoardMembersParams,
  signal?: AbortSignal,
): Promise<BoardMembersResponse> {
  return request<BoardMembersResponse>('/desk/board-members', {
    board_id: params.boardId ?? '',
    board_code: params.boardCode ?? '',
    as_of_date: params.asOfDate ?? '',
    query: params.query ?? '',
    limit: params.limit ?? 50,
    offset: params.offset ?? 0,
    sort: params.sort ?? 'code',
    order: params.order ?? 'asc',
  }, { signal, timeoutMs: 30000 })
}

export type BoardHistoryStatus = 'available' | 'repeated' | 'unavailable'

export interface BoardFlowPoint {
  date: string
  net_inflow: number | null
  pct_change: number | null
  flow_score: number | null
  source_quality: string | null
}

export interface BoardFlowHistoryResponse {
  board: {
    board_id: string
    board_name: string
    board_type: 'industry' | 'concept'
    board_code: string
    source: string | null
  }
  days: number
  status: BoardHistoryStatus
  reason: string | null
  streak: number | null
  streak_status: 'available' | 'repeated' | 'unavailable'
  observations: number
  distinct_values: number
  points: BoardFlowPoint[]
  summary: {
    latest: BoardFlowPoint | null
    max_inflow: number | null
    min_inflow: number | null
    net_inflow_sum: number | null
  }
  notes: string[]
  units: Record<string, string>
}

export interface BoardFlowHistoryParams {
  boardId?: string
  boardCode?: string
  days?: number
}

export function getBoardFlowHistory(
  params: BoardFlowHistoryParams,
  signal?: AbortSignal,
): Promise<BoardFlowHistoryResponse> {
  return request<BoardFlowHistoryResponse>('/desk/board-flow-history', {
    board_id: params.boardId ?? '',
    board_code: params.boardCode ?? '',
    days: params.days ?? 30,
  }, { signal, timeoutMs: 30000 })
}

export interface SecurityBoardItem {
  board_id: string
  board_name: string
  board_type: 'industry' | 'concept'
  board_code: string
  member_count: number
  members_status: 'available' | 'unavailable'
  pct_change: number | null
  net_inflow: number | null
  net_inflow_ratio_pct: number | null
  amount: number | null
  flow_score: number | null
  flow_status: 'available' | 'unavailable'
  trade_date: string | null
  trade_date_source: string | null
  coverage_ratio: number | null
  provider: string | null
  source_quality: string | null
}

export interface SecurityBoardsResponse {
  security_id: string
  as_of_date: string
  snapshot: BoardSnapshot & { dates: string[] }
  industry: SecurityBoardItem[]
  concept: SecurityBoardItem[]
  total: number
  notes: string[]
}

export interface SecurityBoardsParams {
  security: string
  asOfDate?: string
}

export function getSecurityBoards(
  params: SecurityBoardsParams,
  signal?: AbortSignal,
): Promise<SecurityBoardsResponse> {
  return request<SecurityBoardsResponse>('/desk/security-boards', {
    security: params.security,
    as_of_date: params.asOfDate ?? '',
  }, { signal, timeoutMs: 30000 })
}

export function getOverview(signal?: AbortSignal): Promise<MarketOverview> {
  return request<MarketOverview>('/desk/overview', undefined, { signal })
}

export function searchSecurities(query = '', limit = 50, signal?: AbortSignal): Promise<SecuritySearch> {
  return request<SecuritySearch>('/desk/securities', { query, limit }, { signal })
}

export function getKline(
  security: string,
  start: string,
  end: string,
  adjust: 'raw' | 'qfq',
  signal?: AbortSignal,
  freq: KlineFreq = 'day',
): Promise<KlineResponse> {
  // 分钟线只读 stock_min 原始价；adjust 对分钟线无效，后端按 freq 走分钟分支。
  return request<KlineResponse>('/desk/kline',
    { security, start, end, adjust, freq }, { signal, timeoutMs: 30000 })
}


export async function getUniverse(signal?: AbortSignal): Promise<string[]> {
  const payload = await request<{ securities: string[]; count: number }>('/desk/universe', undefined, { signal })
  return payload.securities ?? []
}


export interface SecurityProfileIndustry {
  board_name: string
  as_of_date: string
  source: string | null
}

export interface SecurityProfileQuote {
  date: string | null
  close: number | null
  change_pct: number | null
  amount: number | null
  source: string | null
  suspended: boolean
}

export interface SecurityProfileQfq {
  first_date: string | null
  last_date: string | null
  anchor_date: string | null
  status: string | null
}

/** Collected-only identity card shown by the shared SecurityTag popover. */
export interface SecurityProfile {
  security_id: string
  market: string
  code: string
  name: string | null
  name_decode_status: string | null
  listing: { source: string | null; fetched_at: string | null }
  industry: SecurityProfileIndustry | null
  quote: SecurityProfileQuote | null
  qfq: SecurityProfileQfq | null
  notes: string[]
}

const securityProfileCache = new Map<string, SecurityProfile>()

export async function getSecurityProfile(
  securityId: string,
  signal?: AbortSignal,
): Promise<SecurityProfile> {
  const cached = securityProfileCache.get(securityId)
  if (cached) return cached
  const payload = await request<SecurityProfile>(
    '/desk/security-profile', { security: securityId }, { signal, timeoutMs: 15000 })
  securityProfileCache.set(securityId, payload)
  return payload
}


const securityNameCache = new Map<string, string | null>()

/** Resolve and cache one security display name (used by the shared SecurityTag). */
export async function resolveSecurityName(securityId: string): Promise<string | null> {
  if (securityNameCache.has(securityId)) return securityNameCache.get(securityId) ?? null
  // 调用方可能传 SH600000 / SH:600000 / 600000，统一取出 6 位代码再查询
  const digits = /(\d{6})/.exec(securityId)
  const code = digits ? digits[1] : securityId
  const normalized = securityId.replace(':', '')
  try {
    const payload = await searchSecurities(code, 10)
    // 后端返回 ``SH:600000``，调用方可能传 ``SH600000``，比较时统一去掉冒号
    const match = payload.securities.find(item => item.security_id.replace(':', '') === normalized)
    const name = match?.name ?? null
    securityNameCache.set(securityId, name)
    return name
  } catch {
    return null
  }
}

// ---------------------------------------------------------------------------
// 实时报价（TDX，短 TTL 缓存；指数与个股共用）
// ---------------------------------------------------------------------------
export interface QuoteItem {
  security_id: string
  market: string
  code: string
  name?: string
  kind?: 'index' | 'stock'
  price: number
  last_close: number
  open: number
  high: number
  low: number
  change_pct: number | null
  volume: number
  amount: number
  bid1: number
  ask1: number
  time: string
  source: string
  units?: Record<string, string>
}

export interface QuoteResponse {
  status: 'available'
  as_of: string
  session: 'open' | 'closed'
  source: string
  delayed: boolean
  cache: 'hit' | 'miss'
  ttl_seconds: number
  items: QuoteItem[]
}

export function getQuotes(
  params: { securities?: string[]; indices?: string[] },
  signal?: AbortSignal,
): Promise<QuoteResponse> {
  const query: Record<string, string> = {}
  if (params.securities?.length) query.securities = params.securities.join(',')
  if (params.indices?.length) query.indices = params.indices.join(',')
  return request<QuoteResponse>('/desk/quote', query, { signal, timeoutMs: 10000 })
}
