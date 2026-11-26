import { post, request } from '../../../shared/api/client'

const BASE = '/chanvpa/api'

export interface ChanVpaDefaults {
  security_id: string
  window_days: number
  min_window_days: number
  max_window_days: number
  params_version: string
  params_hash: string
  horizons: number[]
  price_basis: string
  volume_unit: string
  latest_complete_date: string | null
  code_version: string
}

export interface ChanVpaScoreLeaf {
  score: number
  max: number
  status: string
}

export interface ChanVpaScoreGroup {
  score: number
  max: number
  parts: Record<string, ChanVpaScoreLeaf>
}

export interface ChanVpaSignal {
  security_id: string
  name: string | null
  as_of_date: string
  buy_type: string
  structure_state: {
    signal_uid: string | null
    confirmed: boolean
    confirmed_on: string | null
    observed_on: string
    parent_b1: string | null
    pullback_bars: number | null
  }
  prior_advance_pct: number | null
  pullback_pct: number | null
  pullback_volume_ratio: number | null
  vpa_state: {
    demand: boolean
    supply: boolean
    absorption: boolean
    no_supply: boolean
    no_demand: boolean
  }
  score_parts: {
    chan: ChanVpaScoreGroup
    vpa: ChanVpaScoreGroup
    trend: ChanVpaScoreGroup
    risk: ChanVpaScoreGroup
  }
  score_total: number
  grade: string | null
  entry_reference: number
  stop_price: number
  target_price: number | null
  rr: number | null
  valid_if: string[]
  invalid_if: string[]
  executable: boolean
  status: string
  completeness: number
  data_gaps: string[]
  hard_gate: { passed: boolean; reasons: string[] }
}

export interface ChanVpaAlert {
  alert_id: string
  kind: string
  severity: 'critical' | 'warning' | 'info'
  direction: string
  observed_on: string | null
  message: string
  action?: string
  event_id: string | null
}

export interface ChanVpaEvent {
  event_id: string
  kind: string
  direction: string
  observed_on: string | null
  confirmed_on: string | null
  status: string
  status_label: string
  price_trigger: number | null
  price_invalidate: number | null
  score: number | null
  grade: string | null
  executable: boolean
  reason: string | null
}

export interface ChanVpaDistribution {
  status: string
  sample_size: number
  up_probability: number | null
  down_probability: number | null
  flat_probability: number | null
  mean_return: number | null
  median_return: number | null
}

export interface ChanVpaHorizon {
  horizon: number
  basis: string
  status: string
  sample_size: number
  up_probability: number | null
  down_probability: number | null
  flat_probability: number | null
  mean_return: number | null
  median_return: number | null
  base: ChanVpaDistribution
  edge: number | null
  degraded?: boolean
  base_sample_size?: number | null
}

export interface ChanVpaInsight {
  status: string
  security_id: string
  name: string | null
  as_of: string
  alerts: {
    as_of: string
    is_today: boolean
    items: ChanVpaAlert[]
    summary: string
    notes: string[]
  }
  events: {
    as_of: string
    items: ChanVpaEvent[]
    counts: { total: number; confirmed: number; invalidated: number }
  }
  backtest: {
    status: string
    reason?: string
    note?: string
    basis?: 'executable' | 'structure_only' | 'none'
    signal_count?: number
    metrics?: Record<string, number | string | null> | null
    equity_curve?: { date: string; equity: number }[]
    trades?: unknown[]
    config?: Record<string, unknown>
    benchmark?: {
      status: string
      total_return?: number
      max_drawdown?: number
      bars?: number
    }
  }
  vpa_events: {
    as_of: string
    total: number
    truncated: boolean
    items: ChanVpaVpaEvent[]
  }
  probabilities: {
    status: string
    as_of: string | null
    cohort?: string
    cohort_size?: number
    min_samples?: number
    horizons: Record<string, ChanVpaHorizon>
    validation_status: string
    notes: string[]
  }
  recommendation: {
    as_of: string
    state: 'executable' | 'structure_only' | 'no_signal'
    label: string
    horizon: number | null
    basis: string | null
    degraded: boolean
    buy_probability: number | null
    sell_probability: number | null
    flat_probability: number | null
    signal_confirmed_on: string | null
    score: number | null
    grade: string | null
    notes: string[]
  }
  notes: string[]
}

export interface ChanVpaChartBar {
  date: string
  open: number
  high: number
  low: number
  close: number
  vol: number
  amount: number
}

export interface ChanVpaChartSignal {
  dt: string
  direction: number
  text: string
}

export interface ChanVpaChart {
  status: string
  reason?: string
  bars: ChanVpaChartBar[]
  chan: null | {
    fx: { dt: string; mark: 'G' | 'D'; grade?: string }[]
    bi: { sdt: string; edt: string; start: number; end: number; direction?: number }[]
    xd: { sdt: string; edt: string; start: number; end: number; direction?: number }[]
    zs: { sdt: string; edt: string; zg: number; zd: number; zz?: number; level?: number }[]
    signals: ChanVpaChartSignal[]
    adjustment?: string
    note?: string
  }
  vpa: {
    events: {
      date: string
      index: number
      kind: string
      label: string
      tone: 'up' | 'down' | 'flat'
      direction: string
      status: string
    }[]
    truncated: boolean
  }
  meta: {
    schema_version: number
    price_basis: string
    volume_unit: string
    bars: number
    first_date: string | null
    last_date: string | null
  }
}

export interface ChanVpaStructure {
  trend: string | null
  zs_count: number
  bi_count: number
  xd_count: number
  position: 'above' | 'inside' | 'below' | null
  last_zs: { zg: number; zd: number; level: number; sdt: string; edt: string } | null
  signal_counts: Record<string, number>
}

export interface ChanVpaVpaEvent {
  date: string
  index: number
  kind: string
  label: string
  tone: 'up' | 'down' | 'flat'
  direction: string
  status: string
}

export interface ChanVpaScorePart {
  score: number
  max: number
  status: string
  evidence?: Record<string, unknown>
}

export interface ChanVpaScoreModule {
  score: number
  max: number
  completeness: number
  status: string
  band?: string | null
  parts: Record<string, ChanVpaScorePart>
  buy_status?: string
  buy_type?: string | null
  close?: number | null
  supply?: ChanVpaScoreModule
  demand?: ChanVpaScoreModule
}

export interface ChanVpaScoreSystem {
  version: string
  hash: string
  as_of: string
  status: string
  composite: number | null
  modules: {
    chan: ChanVpaScoreModule
    vpa: ChanVpaScoreModule
    trend: ChanVpaScoreModule
  }
  advice: {
    level: string
    tone: 'positive' | 'caution' | 'neutral' | 'negative' | 'unknown' | string
    label: string
    action: string
    composite: number | null
    composite_band: string | null
    summary: string
    notes: string[]
  }
  gates: {
    decision: string
    label: string
    phase: number | null
    phase_label: string | null
    reasons: string[]
    unmet: string[]
  }
  reasons: { positive: string[]; negative: string[] }
  credibility: { level: string; completeness: number; notes: string[] }
  buy: { type: string | null; status: string }
  data_gaps: string[]
  phase_change?: {
    previous_as_of: string | null
    previous_phase: number | null
    previous_label: string | null
    previous_composite: number | null
    changed: boolean
    direction: 'advance' | 'regress' | 'stay' | 'none' | 'unknown' | string
    current_phase: number | null
    current_label: string | null
  }
}

export interface ChanVpaAnalysis {
  status: string
  security_id: string
  name: string | null
  as_of_date: string
  window: [string | null, string | null]
  analysis_window_days: number
  bars: number
  signals: ChanVpaSignal[]
  structure: ChanVpaStructure | null
  score_system?: ChanVpaScoreSystem | null
  notes: string[]
  meta: {
    snapshot_id: string | null
    snapshot_kind: string | null
    coverage: string | null
    structure_price_basis: string | null
    volume_unit: string | null
    chan_params_hash: string | null
    chanvpa_params_hash: string | null
    vpa_params_hash: string | null
    series_fingerprint: string | null
    historical_pit_verified: boolean | null
    last_close: number | null
  }
  insight?: ChanVpaInsight
  chart?: ChanVpaChart
  request?: { security_id: string; as_of: string; window_days: number }
}

export interface ChanVpaAnalyzeRequest {
  security_id: string
  as_of?: string
  window_days?: number
  include_insight?: boolean
}

export interface ChanVpaRankRow {
  rank: number
  security_id: string
  name: string | null
  composite?: number | null
  phase?: number | null
  phase_label?: string | null
  decision?: string | null
  advice?: string | null
  advice_tone?: string | null
  confirmed_on: string
  observed_on: string | null
  score: number | null
  grade: string | null
  executable: boolean
  close: number | null
  stop: number | null
  rr: number | null
  pullback_ratio: number | null
  confirm_age_bars: number | null
  up_probability: number | null
  down_probability: number | null
  flat_probability: number | null
  basis: string | null
  sample_size: number | null
  edge: number | null
}

export interface ChanVpaRank {
  status: string
  as_of: string | null
  generated_at?: string
  phase?: string | null
  done?: number
  total?: number
  progress?: number
  reason?: string
  elapsed_seconds?: number
  ranking?: string
  coverage?: {
    universe: number
    excluded: number
    prefiltered: number
    candidates: number
    analyzed: number
    with_signal: number
    failed: number
  }
  pooled?: {
    horizon: number
    sample_size: number
    up_probability?: number | null
    basis?: string
    min_samples?: number
    prior_strength?: number
  }
  rows: ChanVpaRankRow[]
  notes?: string[]
  failures?: string[]
  request?: Record<string, unknown>
}

export interface ChanVpaRankQuery {
  ranking?: 'composite' | 'b2_probability'
  horizon?: number
  window?: number
  exclude_st?: boolean
  lookback_days?: number
  limit?: number
}

export function getChanVpaRank(query: ChanVpaRankQuery = {}): Promise<ChanVpaRank> {
  return request<ChanVpaRank>(`${BASE}/rank`,
    { ...query } as Record<string, string | number | boolean | null | undefined>)
}

export function refreshChanVpaRank(body: ChanVpaRankQuery = {}): Promise<ChanVpaRank> {
  return post<ChanVpaRank>(`${BASE}/rank`, body)
}

export function getChanVpaDefaults(): Promise<ChanVpaDefaults> {
  return request<ChanVpaDefaults>(`${BASE}/defaults`)
}

export function analyzeChanVpa(body: ChanVpaAnalyzeRequest): Promise<ChanVpaAnalysis> {
  return post<ChanVpaAnalysis>(`${BASE}/analyze`, body, { timeoutMs: 60000 })
}
