import { post, request } from '../../../shared/api/client'

const BASE = '/dragon/api'

export interface DragonDefaults {
  status: string
  strategy_id: string
  as_of: string | null
  parameters: Record<string, unknown>
  parameters_hash: string
  coverage: Record<string, number>
  unavailable: Array<{ field: string; label?: string; reason: string }>
  methodology: string[]
}

export interface DragonRun {
  run_id: string
  status: string
  phase?: string
  as_of?: string | null
  scope?: string
  candidate_count?: number
  event_count?: number
  parameters_hash?: string
  board_basis?: string | null
  board_pit?: boolean | null
  board_count?: number
  board_stale?: boolean | null
  filtered_count?: number
  pit_warnings?: string[]
  regime_state?: string | null
  regime_label?: string | null
  regime_factors?: Record<string, number | boolean | null>
  diagnostics?: string[]
  error?: string | null
  created_at?: string
  finished_at?: string | null
}

export interface DragonCandidate {
  security_id: string
  name?: string | null
  board_id?: string
  board_name?: string
  score: number
  rank: number
  stage: string
  filter_reason?: string
  metrics?: {
    close?: number | null
    ret?: number | null
    limit_up?: boolean
    consec_limit?: number
    amount?: number | null
    amount_ma20?: number | null
    top1_days?: number | null
    top1_ratio?: number | null
    anti_drop?: number | null
    first_limit_rank?: number | null
    listed_days?: number | null
    listed_bars_proxy?: number | null
  }
  evidence?: Record<string, number | string | null>
  top_risk?: DragonTopRisk
  second_wave?: DragonSecondWave
}

export interface DragonTopRisk {
  status: string
  as_of?: string
  signals?: Record<string, number | boolean>
  risk_score?: number | null
  hard_signals?: string[]
  unavailable?: string[]
  methodology?: string[]
}

export interface DragonSecondWave {
  status: string
  state: string
  eligible?: boolean
  as_of?: string
  A?: Record<string, number | string | null>
  washout?: Record<string, number | string | null>
  factors?: Record<string, number | boolean | null>
  conditions?: Record<string, boolean>
  methodology?: string[]
}

export interface DragonEvent {
  event_id: string
  security_id: string
  name?: string | null
  board_id?: string
  event_date: string
  event_type: string
  stage: string
  score?: number
  reason?: string
}

export interface DragonFiltered {
  security_id: string
  name?: string | null
  board_id?: string
  board_name?: string
  score?: number
  reason: string
  amount_ma20?: number | null
  threshold?: number
}

export interface DragonCandidatesResponse {
  status: string
  run: DragonRun
  items: DragonCandidate[]
  events: DragonEvent[]
  filtered?: DragonFiltered[]
}

export interface DragonProbabilityHorizon {
  horizon: number
  samples: number
  wins: number
  probability: number | null
  mean_return: number | null
  interval?: { low: number; high: number; method: string } | null
  basis: string
  degraded: boolean
  basis_fallback?: string
  signal_stats?: {
    samples: number
    wins: number
    probability: number | null
    mean_return: number | null
  }
}

export interface DragonInsight {
  status: string
  strategy_id: string
  security_id: string
  name?: string | null
  board_name?: string | null
  as_of: string
  signal_basis?: string
  alerts: {
    as_of: string
    items: DragonEvent[]
    note: string
  }
  events: { items: DragonEvent[]; count: number }
  backtest: {
    status: string
    metrics: Record<string, number | null>
    trades: Array<Record<string, unknown>>
    equity_curve: Array<{ date: string; equity: number }>
    open_position: Record<string, unknown> | null
    audit: { passed: boolean; issues: string[] }
    errors: string[]
  }
  probability: {
    as_of: string
    horizons: Record<string, DragonProbabilityHorizon>
    baseline: Record<string, DragonProbabilityHorizon>
    min_condition_samples: number
    methodology: string[]
  }
  unavailable: Array<{ field: string; label?: string; reason: string }>
  methodology: string[]
}

export function getDefaults(): Promise<DragonDefaults> {
  return request<DragonDefaults>(`${BASE}/defaults`)
}

export function listRuns(limit = 20): Promise<{ status: string; items: DragonRun[] }> {
  return request<{ status: string; items: DragonRun[] }>(`${BASE}/runs`, { limit })
}

export interface DragonHistoryDay {
  as_of: string
  run_id: string
  status: string
  candidate_count: number | null
  event_count: number | null
  filtered_count: number | null
  board_basis?: string | null
  board_pit?: boolean | null
  created_at?: string
  top: DragonCandidate[]
}

/** 每日推荐历史（按 as_of 倒序，limit<=250、top<=50）。 */
export function getHistory(limit = 30, top = 10): Promise<{ status: string; items: DragonHistoryDay[] }> {
  return request<{ status: string; items: DragonHistoryDay[] }>(`${BASE}/history`, { limit, top })
}

export function getRun(runId: string): Promise<{ status: string; run: DragonRun }> {
  return request<{ status: string; run: DragonRun }>(`${BASE}/scans/${runId}`)
}

export function getCandidates(runId: string, limit = 500): Promise<DragonCandidatesResponse> {
  return request<DragonCandidatesResponse>(`${BASE}/scans/${runId}/candidates`, { limit })
}

export function submitScan(body: {
  scope: 'all' | 'specified'
  securities?: string[]
  as_of?: string | null
  board_limit?: number
  max_candidates?: number
}): Promise<{ status: string; run_id: string; run: DragonRun }> {
  return post(`${BASE}/scans`, body)
}

export function getInsight(
  securityId: string,
  params: { as_of?: string | null; name?: string | null; board_name?: string | null;
    run_id?: string | null } = {},
): Promise<DragonInsight> {
  return request<DragonInsight>(`${BASE}/insight`, { security_id: securityId, ...params })
}
