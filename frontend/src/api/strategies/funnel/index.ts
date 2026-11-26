import { post, request } from '../../../shared/api/client'

const BASE = '/strategies/funnel/api'

export interface FunnelDefaults {
  as_of_date?: string
  target_date?: string
  latest_trade_date?: string
  date_semantics?: string
  parameter_version?: string
}

export interface PreflightComponent {
  component: string
  status: string
  count?: number
  reason?: string
  sample_date?: string
  snapshot_id?: string
  security_count?: number
  failed_count?: number
}

export interface FunnelPreflight {
  ready?: boolean
  blocking_reasons?: string[]
  components?: PreflightComponent[]
  raw_securities_observed?: number
  parameter_version?: string
}

export interface FunnelRun {
  run_id: string
  status: string
  phase?: string
  parameters: {
    as_of_date: string
    target_date: string
    budget_yuan?: number | string
  }
  processed?: number
  total?: number
  created_at?: string
  finished_at?: string
  parameter_version?: string
  signal_counts?: Record<string, number>
  status_counts?: Record<string, number>
  [key: string]: unknown
}

export interface FunnelCandidate {
  security_id: string
  name?: string | null
  signal?: string
  sector?: string | null
  status?: string
  capacity_pass?: boolean
  scores?: Record<string, number | null>
  details?: Record<string, unknown>
  reasons?: string[]
  [key: string]: unknown
}

export interface CandidatePage {
  total: number
  items: FunnelCandidate[]
  summary?: Record<string, unknown>
  run_id: string
  offset: number
  limit: number
}

export interface FunnelLogItem {
  sequence: number
  message?: string
  level?: string
  created_at?: string
  [key: string]: unknown
}

export interface FunnelLogs {
  run_id: string
  items: FunnelLogItem[]
  next: number
  latest: number | null
  available: boolean
}

export interface FunnelStockBar {
  date: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  amount: number
  adj?: number | null
  anchor?: string | null
  algorithm?: string | null
}

export interface FunnelBars {
  security_id: string
  run_id: string
  snapshot_id: string
  as_of_date: string
  adjustment: string
  bars: FunnelStockBar[]
  first_date: string
  last_date: string
  bar_count: number
  complete: boolean
  anchor?: string | null
  algorithm?: string | null
  units?: Record<string, string>
  snapshot_status?: string
  snapshot_security_count?: number
  snapshot_failed_count?: number
  warnings?: string[]
}

export interface FunnelStockSummary {
  security_id: string
  run_id?: string
  snapshot_id?: string
  as_of_date?: string
  target_date?: string
  name?: string | null
  code?: string
  quote?: {
    raw_close?: number | null
    pct_change?: number | null
    amount_yi?: number | null
    observed_date?: string | null
    source?: string | null
    qfq_close?: number | null
  }
  candidate?: FunnelCandidate | null
  strategy?: {
    signal?: string | null
    scores?: Record<string, number | null>
    reasons?: string[]
    model_version?: string | null
    calibration_version?: string | null
    parameter_version?: string | null
    parameter_hash?: string | null
  } | null
  quality?: {
    bar_count?: number
    complete?: boolean
    first_date?: string | null
    last_date?: string | null
  }
  [key: string]: unknown
}

export interface FunnelSignalRow {
  run_id?: string
  as_of_date?: string
  target_date?: string
  created_at?: string
  run_status?: string
  security_id?: string
  name?: string | null
  sector?: string | null
  signal?: string
  status?: string
  scores?: Record<string, number | null>
  raw_close?: number | null
  pct_change?: number | null
  model_version?: string | null
  parameter_version?: string | null
  parameter_hash?: string | null
  reasons?: string[]
  adjusted_price_plan?: Record<string, number | null>
  [key: string]: unknown
}

export interface FunnelSnapshot {
  run: FunnelRun
  candidate: FunnelCandidate
}

export interface FunnelModel {
  model_version: string
  status?: string
  active?: boolean
  source?: string
  artifact_sha256?: string
  artifact_path?: string
  manifest_path?: string
  training_end_date_upper_bound?: string
  availability_date?: string
  runtime_version?: string
  training_data_window?: Record<string, unknown>
  metrics?: Record<string, number | null>
  [key: string]: unknown
}

export interface FunnelModelList {
  items: FunnelModel[]
  active: FunnelModel | null
  runtime: Record<string, unknown> | null
  active_manifest?: string
}

export interface FunnelTrainingRun {
  training_run_id: string
  status: string
  phase?: string
  started_at?: string
  completed_at?: string
  model_version?: string | null
  error?: string | null
  metrics?: Record<string, number | null>
  config?: Record<string, unknown>
  pid?: number
  log_path?: string
  [key: string]: unknown
}

export interface TrainingPage {
  items: FunnelTrainingRun[]
  active: FunnelTrainingRun | null
}

export interface TrainingWindow {
  as_of: string
  available_dates: number
  first_date?: string | null
  last_date?: string | null
  recommended: {
    train_days: number
    valid_days: number
    test_days: number
    gap_days: number
    horizon: number
  }
  max_train_days: number
  feasible: boolean
  reason?: string
  constraints?: Record<string, unknown>
}

export interface BacktestGroup {
  signal: string
  horizon: number
  n: number
  wins: number
  win_rate: number
  win_rate_ci95: [number | null, number | null]
  average_net_return: number | null
  median_net_return: number | null
  stdev_net_return?: number
  min_net_return?: number
  max_net_return?: number
  profit_factor: number | null
  benchmark_n: number
  excess_win_rate: number | null
  average_excess_return: number | null
}

export interface BacktestSummary {
  run_id?: string | null
  signal?: string
  horizon?: number | null
  total_rows: number
  matured_rows: number
  pending: Record<string, number>
  data_modes?: Record<string, number>
  groups: BacktestGroup[]
}

export interface PitComponent {
  component: string
  status: string
  observed: unknown
  required: unknown
  reason?: string | null
}

export interface PitAudit {
  run_id?: string | null
  as_of_date: string
  data_mode: string
  status: string
  ready: boolean
  components: PitComponent[]
  blocking_reasons: string[]
}

export interface PaperAccount {
  account_cookie: string
  balance?: number | null
  available?: number | null
  positions?: number
  [key: string]: unknown
}

export interface PaperPositionDecision {
  run_id?: string
  as_of_date?: string | null
  signal_created_at?: string | null
  signal?: string
  status?: string
  reasons?: string[]
  scores?: Record<string, number>
  model_version?: string | null
  calibration_version?: string | null
  parameter_version?: string | null
  source_commit?: string | null
  production_eligible?: boolean
  capacity_pass?: boolean
  layers_passed?: number | null
  sector?: string | null
  industry?: string | null
  cycle_sector?: string | null
  market_phase?: string | null
  profile_type?: string | null
  price_plan?: Record<string, number>
  adjustment_anchor?: string | null
  raw_close?: number | null
  pct_change?: number | null
}

export interface PaperPositionTask {
  task_id: string
  run_id: string
  security_id: string
  name?: string | null
  signal?: string
  status: string
  quantity: number
  entry_limit?: number | null
  stop_price?: number | null
  target_price?: number | null
  entry_date?: string | null
  entry_price?: number | null
  exit_date?: string | null
  exit_price?: number | null
  exit_reason?: string | null
  realized_pnl?: number | null
  blocked_reason?: string | null
  last_bar_at?: string | null
  decision?: PaperPositionDecision | null
  created_at?: string | null
  updated_at?: string | null
  [key: string]: unknown
}

export async function listPaperAccounts(signal?: AbortSignal): Promise<PaperAccount[]> {
  const payload = await request<{ items: PaperAccount[] }>(
    `${BASE}/positions/accounts`, undefined, { signal })
  return payload.items ?? []
}

export async function listPaperPositions(
  runId?: string, signal?: AbortSignal,
): Promise<PaperPositionTask[]> {
  const payload = await request<{ items: PaperPositionTask[] }>(
    `${BASE}/positions`, { run_id: runId }, { signal })
  return payload.items ?? []
}

export function createPaperPosition(
  body: { run_id: string; security_id: string; account_cookie?: string; quantity?: number },
  signal?: AbortSignal,
): Promise<PaperPositionTask> {
  return post<PaperPositionTask>(`${BASE}/positions`, body, { signal, timeoutMs: 30000 })
}

export function cancelPaperPosition(taskId: string, signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/positions/${encodeURIComponent(taskId)}/cancel`, {}, { signal })
}

export function monitorPaperPositions(signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/positions/monitor`, {}, { signal, timeoutMs: 120000 })
}

export function refreshHeldBars(signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/positions/refresh-bars`, {}, { signal, timeoutMs: 180000 })
}

export function getPitAudit(runId: string, signal?: AbortSignal): Promise<PitAudit> {
  return request<PitAudit>(`${BASE}/runs/${runId}/pit`, undefined, { signal, timeoutMs: 30000 })
}

export function getBacktestSummary(
  params: { run_id?: string; signal?: string; horizon?: number; start?: string; end?: string } = {},
  signal?: AbortSignal,
): Promise<BacktestSummary> {
  return request<BacktestSummary>(`${BASE}/backtest/summary`, params, { signal, timeoutMs: 30000 })
}

export function refreshBacktest(runId: string, signal?: AbortSignal): Promise<BacktestSummary> {
  return post<BacktestSummary>(
    `${BASE}/backtest/refresh?run_id=${encodeURIComponent(runId)}`, {}, { signal, timeoutMs: 120000 })
}

export function getDefaults(signal?: AbortSignal): Promise<FunnelDefaults> {
  return request<FunnelDefaults>(`${BASE}/defaults`, undefined, { signal })
}

export function getPreflight(asOfDate: string, signal?: AbortSignal): Promise<FunnelPreflight> {
  return request<FunnelPreflight>(`${BASE}/preflight`, { as_of_date: asOfDate }, { signal })
}

export async function listRuns(signal?: AbortSignal): Promise<FunnelRun[]> {
  const payload = await request<{ items: FunnelRun[] }>(`${BASE}/runs`, undefined, { signal })
  return payload.items ?? []
}

export function createRun(
  body: { as_of_date: string; target_date: string; budget_yuan: string | number },
  signal?: AbortSignal,
): Promise<{ run_id: string; status: string }> {
  return post(`${BASE}/runs`, body, { signal, timeoutMs: 30000 })
}

export function getRun(runId: string, signal?: AbortSignal): Promise<FunnelRun> {
  return request<FunnelRun>(`${BASE}/runs/${runId}`, undefined, { signal })
}

export async function getCandidates(
  runId: string,
  params: { offset?: number; limit?: number; signal?: string; sort?: string; q?: string; sector?: string } = {},
  signal?: AbortSignal,
): Promise<CandidatePage> {
  return request<CandidatePage>(`${BASE}/runs/${runId}/candidates`, {
    offset: params.offset ?? 0,
    limit: params.limit ?? 50,
    signal: params.signal ?? 'all',
    sort: params.sort ?? 'rank',
    q: params.q ?? '',
    sector: params.sector ?? '',
  }, { signal })
}

export function getLogs(runId: string, after = 0, limit = 500, signal?: AbortSignal): Promise<FunnelLogs> {
  return request<FunnelLogs>(`${BASE}/runs/${runId}/logs`, { after, limit }, { signal })
}

export function cancelRun(runId: string, signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/runs/${runId}/cancel`, {}, { signal })
}

export function getStockSummary(securityId: string, runId?: string, signal?: AbortSignal): Promise<FunnelStockSummary> {
  return request<FunnelStockSummary>(`${BASE}/stocks/${securityId}/summary`, { run_id: runId }, { signal })
}

export function getStockBars(
  securityId: string,
  params: { adjustment?: 'qfq' | 'raw'; limit?: number; runId?: string } = {},
  signal?: AbortSignal,
): Promise<FunnelBars> {
  return request<FunnelBars>(`${BASE}/stocks/${securityId}/bars`, {
    adjustment: params.adjustment ?? 'qfq',
    limit: params.limit ?? 400,
    run_id: params.runId,
  }, { signal, timeoutMs: 40000 })
}

export async function getStockSignals(
  securityId: string,
  params: { limit?: number } = {},
  signal?: AbortSignal,
): Promise<FunnelSignalRow[]> {
  const payload = await request<{ items: FunnelSignalRow[] }>(
    `${BASE}/stocks/${securityId}/signals`, { limit: params.limit ?? 100 }, { signal })
  return payload.items ?? []
}

export function getStockSnapshot(
  securityId: string,
  runId: string,
  signal?: AbortSignal,
): Promise<FunnelSnapshot> {
  return request<FunnelSnapshot>(
    `${BASE}/stocks/${securityId}/signals/${runId}`, undefined, { signal })
}

export function listModels(signal?: AbortSignal): Promise<FunnelModelList> {
  return request<FunnelModelList>(`${BASE}/models`, undefined, { signal })
}

export function activateModel(version: string, signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/models/${encodeURIComponent(version)}/activate`, {}, { signal, timeoutMs: 30000 })
}

export function reloadModel(signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post(`${BASE}/models/reload`, {}, { signal, timeoutMs: 30000 })
}

export function getTrainingWindow(asOf: string, horizon = 10, signal?: AbortSignal): Promise<TrainingWindow> {
  return request<TrainingWindow>(`${BASE}/models/train/window`, { as_of: asOf, horizon }, { signal })
}

export function startTraining(
  body: {
    as_of: string
    limit?: number
    n_estimators?: number
    n_jobs?: number
    activate?: boolean
    train_days?: number
    valid_days?: number
    test_days?: number
    gap_days?: number
    horizon?: number
  },
  signal?: AbortSignal,
): Promise<{ training_run_id: string; pid: number; log_path: string }> {
  return post(`${BASE}/models/train`, body, { signal, timeoutMs: 60000 })
}

export function listTrainingRuns(signal?: AbortSignal): Promise<TrainingPage> {
  return request<TrainingPage>(`${BASE}/training`, undefined, { signal })
}

export function getTrainingRun(trainingRunId: string, signal?: AbortSignal): Promise<FunnelTrainingRun> {
  return request<FunnelTrainingRun>(`${BASE}/training/${trainingRunId}`, undefined, { signal })
}
