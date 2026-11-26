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

export interface KlineResponse {
  security: string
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
): Promise<KlineResponse> {
  return request<KlineResponse>('/desk/kline', { security, start, end, adjust }, { signal, timeoutMs: 30000 })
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
