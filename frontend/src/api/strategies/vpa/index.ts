import { post, request } from '../../../shared/api/client'

const BASE = '/vpa/api'

export interface VpaDefaults {
  security_id: string
  start_date: string
  end_date: string | null
  mode?: string
  historical_pit_verified?: boolean
  security_name?: string | null
  latest_raw?: VpaRawQuote
  parameters: { version: string; minimum_bars?: number; [key: string]: unknown }
  policy: {
    default_initial_cash: number
    default_maximum_position_fraction: number
    maximum_holding_sessions: number
    stamp_policy_window?: string[]
    costs?: Record<string, unknown>
    [key: string]: unknown
  }
  [key: string]: unknown
}

export interface VpaSecurity {
  security_id: string
  name?: string | null
  market?: string
  code?: string
}

export interface VpaRawQuote {
  date: string | null
  close: number | null
  previous_close: number | null
  change_pct: number | null
}

export interface VpaHotSecurity {
  security_id: string
  name: string | null
  position_operations: number
  last_position_at: string | null
  views: number
  last_viewed_at: string | null
  last_activity_at: string | null
  models: string[]
  latest_date: string | null
  latest_close: number | null
  score: number
}

export interface VpaHotResponse {
  status: string
  items: VpaHotSecurity[]
  limit: number
  window_days: number
  environment?: string
  as_of?: string
  methodology?: string[]
  unavailable?: Array<{ field: string; label?: string; reason: string }>
}

export interface VpaScanEvent {
  observed_on?: string | null
  confirmed_on?: string | null
  kind?: string
  direction?: string
  status?: string
}

export interface VpaScanSummary {
  security_id: string
  name?: string | null
  as_of_date: string
  bar_date?: string | null
  bar_time?: string | null
  status: string
  bias?: string | null
  stage_hypothesis?: string | null
  evidence_strength?: string | null
  validation_status?: string | null
  probability?: VpaProbability | null
  alerts?: { critical?: number; warning?: number; info?: number }
  event_count?: number
  latest_events?: VpaScanEvent[]
  last_close?: number | null
  coverage?: string | null
  snapshot_id?: string | null
  snapshot_kind?: string | null
  effective_start?: string | null
  effective_end?: string | null
  bar_count?: number
  run_id?: string
  error?: string | null
  [key: string]: unknown
}

export interface VpaScanRun {
  run_id: string
  status: string
  as_of_date: string
  timeframe?: 'day' | '60min'
  total: number
  processed: number
  succeeded: number
  failed: number
  unavailable: number
  created_at: string
  finished_at?: string | null
  progress?: number
  elapsed_seconds?: number
  reasons?: string[]
  [key: string]: unknown
}

export interface VpaBar {
  date: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  amount?: number
}

export interface VpaEvent {
  event_id?: string
  kind?: string
  direction?: string
  observed_on?: string
  confirmed_on?: string | null
  status?: string
  reference?: string
  evidence?: Record<string, unknown>
  confirm_above?: number | null
  confirm_below?: number | null
  invalidate_below?: number | null
  invalidate_above?: number | null
  [key: string]: unknown
}

export interface VpaProbability {
  horizon: number
  direction: string
  up_probability: number
  down_probability: number
  sample_size: number
  basis: string
  model?: string
  edge?: number | null
  oos_skill?: number | null
  oos_t?: number | null
  predictive_status?: string
  evidence_grade?: string
  validation_status?: string
}

export interface VpaOosMetrics {
  status?: string
  sample_size?: number
  brier_score?: number
  brier_baseline?: number
  brier_skill_score?: number
  brier_skill_t?: number
  log_loss?: number
  accuracy?: number
}

export interface VpaForecastCandidate {
  model: string
  basis: string
  sample_size: number
  oos: VpaOosMetrics
  selection_score: number
}

export interface VpaHorizonForecast {
  status: string
  horizon: number
  basis: string
  selected_model?: string
  predictive_status?: string
  evidence_grade?: string
  sample_size: number
  up_probability?: number
  down_probability?: number
  flat_probability?: number
  up_interval_95?: [number, number]
  mean_return?: number
  median_return?: number
  base_up_probability?: number
  edge?: number | null
  oos?: VpaOosMetrics
  candidates?: VpaForecastCandidate[]
  validation_status?: string
}

export interface VpaAlert {
  alert_id: string
  event_id?: string | null
  kind: string
  severity: 'critical' | 'warning' | 'info'
  direction: string
  status: string
  observed_on: string
  confirmed_on?: string | null
  message: string
  action?: string
  trigger?: Record<string, number> | null
  invalidation?: Record<string, number> | null
  relative_volume?: number | null
  reference?: string
  probability?: VpaProbability | null
}

export interface VpaAlerts {
  items?: VpaAlert[]
  summary?: { critical?: number; warning?: number; info?: number; total?: number }
  generated_on?: string
  validation_status?: string
}

export interface VpaForecast {
  status?: string
  signal?: Record<string, unknown> | null
  horizons?: Record<string, VpaHorizonForecast>
  probability?: VpaProbability | null
  validation_status?: string
  notes?: string[]
}

export interface VpaOutlook {
  bias?: string
  evidence_strength?: string
  stage_hypothesis?: string
  validation_status?: string
  probability?: VpaProbability | null
  horizon_forecasts?: Record<string, VpaHorizonForecast> | null
  forecast?: VpaForecast | null
  alerts?: VpaAlerts | null
  patterns?: Array<Record<string, unknown>>
  multi_timeframe?: Record<string, unknown>
  scenarios?: Record<string, Record<string, unknown>>
  [key: string]: unknown
}

export interface VpaAnalysis {
  status?: string
  outlook?: VpaOutlook | null
  features?: Record<string, unknown> | null
  structure?: Record<string, unknown> | null
  events?: VpaEvent[]
  [key: string]: unknown
}

export interface VpaChart {
  status?: string
  security_id: string
  security_name?: string | null
  security_source?: string | null
  timeframe?: 'day' | '60min'
  bar_time?: string | null
  snapshot_id?: string | null
  bars?: VpaBar[]
  analysis?: VpaAnalysis
  analysis_status?: 'ready' | 'deferred'
  indicators?: Record<string, unknown>
  historical_pit_verified?: boolean
  available_at?: string | null
  latest_raw?: VpaRawQuote | null
  snapshot_latest_date?: string | null
  coverage?: 'full' | 'partial'
  snapshot_coverage?: { start: string; end: string }
  requested_start?: string
  requested_end?: string
  effective_start?: string
  effective_end?: string
  error?: string
}

export interface VpaChartAnalysis {
  status?: string
  analysis?: VpaAnalysis
  analysis_status?: 'ready'
  cached?: boolean
  snapshot_id?: string | null
  timeframe?: 'day' | '60min'
  security_id?: string
  mode?: string
}

export interface VpaRun {
  run_id: string
  status: string
  timeframe?: 'day' | '60min'
  request?: {
    security_id?: string
    kind?: string
    timeframe?: 'day' | '60min'
    [key: string]: unknown
  }
  result?: Record<string, unknown>
  errors?: string[]
  security_id?: string
  kind?: string
  processed?: number
  total?: number
  progress?: number
  created_at?: string
  finished_at?: string
  [key: string]: unknown
}

export interface VpaBacktestRequest {
  trade_start: string
  initial_cash: string
  maximum_position_fraction: string
  maximum_holding_sessions: number
  costs: {
    commission_rate: string
    minimum_commission: string
    transfer_rate: string
    sell_stamp_rate: string
    slippage_bps: string
  }
}

export interface VpaRequest {
  security_id: string
  start_date: string
  end_date?: string
  mode?: string
  snapshot_id?: string
  timeframe?: 'day' | '60min'
}

export function getDefaults(signal?: AbortSignal): Promise<VpaDefaults> {
  return request<VpaDefaults>(`${BASE}/defaults`, undefined, { signal })
}

export async function searchSecurities(query: string, limit = 30, signal?: AbortSignal): Promise<VpaSecurity[]> {
  const payload = await request<{ items: VpaSecurity[] }>(`${BASE}/securities`, { q: query, limit }, { signal })
  return payload.items ?? []
}

export function getChart(body: VpaRequest, signal?: AbortSignal): Promise<VpaChart> {
  return post<VpaChart>(`${BASE}/chart`, body, { signal, timeoutMs: 45000 })
}

/** Bars/indicators only; analysis is fetched separately with getChartAnalysis. */
export function getChartBars(body: VpaRequest, signal?: AbortSignal): Promise<VpaChart> {
  return post<VpaChart>(`${BASE}/chart`, { ...body, include_analysis: false },
                        { signal, timeoutMs: 45000 })
}

export function getChartAnalysis(body: VpaRequest, signal?: AbortSignal): Promise<VpaChartAnalysis> {
  return post<VpaChartAnalysis>(`${BASE}/analysis`, body, { signal, timeoutMs: 45000 })
}

export function getPreflight(body: VpaRequest, signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/preflight`, body, { signal, timeoutMs: 45000 })
}

export async function listRuns(signal?: AbortSignal): Promise<VpaRun[]> {
  const payload = await request<{ items: VpaRun[] }>(`${BASE}/runs`, undefined, { signal })
  return payload.items ?? []
}

export function getHotSecurities(limit = 10, windowDays = 90, signal?: AbortSignal): Promise<VpaHotResponse> {
  return request<VpaHotResponse>(`${BASE}/hot`, { limit, window_days: windowDays }, { signal })
}

export function recordSecurityView(securityId: string): Promise<{ status: string; security_id: string; view_count: number }> {
  return post(`${BASE}/views`, { security_id: securityId })
}

export async function listScanRuns(limit = 10, timeframe: 'day' | '60min' = 'day',
                                   signal?: AbortSignal): Promise<VpaScanRun[]> {
  const payload = await request<{ items: VpaScanRun[] }>(`${BASE}/scans`,
                                                         { limit, timeframe }, { signal })
  return payload.items ?? []
}

export async function listLatestScans(
  limit = 50, asOf?: string, status?: string, sort: 'attention' | 'code' = 'attention',
  timeframe: 'day' | '60min' = 'day', signal?: AbortSignal,
): Promise<VpaScanSummary[]> {
  const payload = await request<{ items: VpaScanSummary[] }>(
    `${BASE}/scans/latest`, { limit, as_of: asOf, status, sort, timeframe },
    { signal, timeoutMs: 30000 })
  return payload.items ?? []
}

export function triggerScan(
  body: { limit?: number; as_of_date?: string; timeframe?: 'day' | '60min' } = {},
): Promise<{ status: string; run_id: string }> {
  return post(`${BASE}/scans`, body, { timeoutMs: 30000 })
}

export function getRun(runId: string, signal?: AbortSignal): Promise<VpaRun> {
  return request<VpaRun>(`${BASE}/runs/${runId}`, undefined, { signal })
}

export async function getRunRows(
  runId: string,
  detail: 'events' | 'trades',
  offset = 0,
  limit = 100,
  signal?: AbortSignal,
): Promise<Record<string, unknown>[]> {
  const payload = await request<{ items: Record<string, unknown>[] }>(
    `${BASE}/runs/${runId}/${detail}`, { offset, limit }, { signal })
  return payload.items ?? []
}

export function submitRun(body: Record<string, unknown>, signal?: AbortSignal): Promise<VpaRun> {
  return post<VpaRun>(`${BASE}/runs`, body, { signal, timeoutMs: 45000 })
}

export function cancelRun(runId: string, signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/runs/${runId}/cancel`, {}, { signal })
}
