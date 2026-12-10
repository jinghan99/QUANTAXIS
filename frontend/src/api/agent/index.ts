/** AI 研究助手：模型配置、健康检查、对话与运行记录。 */

import { post, request, streamJson, type RequestOptions } from '../../shared/api/client'

export type AgentProviderType = 'openai_compatible' | 'ollama'

export interface AgentProviderSettings {
  label: string
  type: AgentProviderType
  base_url: string
  model: string
  temperature: number
  max_steps: number
  timeout_s: number
  has_key: boolean
  key_hint: string
}

export interface AgentSettings {
  environment: string | null
  active: string | null
  config_version: number
  updated_at: string | null
  updated_by: string | null
  providers: Record<string, AgentProviderSettings>
}

export interface AgentProviderInput {
  label?: string
  type: AgentProviderType
  base_url: string
  model: string
  temperature: number
  max_steps: number
  timeout_s: number
  api_key?: string
}

export interface AgentSettingsPayload {
  active?: string | null
  providers: Record<string, AgentProviderInput>
  remove?: string[]
}

export interface AgentSettingsResponse {
  status: string
  settings: AgentSettings
  options: {
    types: Array<{ value: AgentProviderType; label: string }>
    defaults: {
      temperature: number
      max_steps: number
      timeout_s: number
      ollama_base_url: string
    }
  }
}

export interface AgentHealth {
  status: 'available' | 'degraded' | 'unavailable'
  engine?: 'ready' | 'missing'
  provider_id?: string
  label?: string
  type?: string
  model?: string
  config_version?: number
  error: string | null
}

export interface AgentTestResult {
  status: 'available' | 'failed'
  model?: string
  latency_ms?: number
  reply_preview?: string
  error?: string
}

export interface AgentCitation {
  tool: string
  label: string
  status: string
  as_of: string | null
  source: string | null
}

export interface AgentToolCall {
  tool: string
  status: string
  args: Record<string, unknown>
  as_of: string | null
  source: string | null
  elapsed_ms: number
  error: string | null
}

export interface AgentChatResult {
  run_id: string
  status: 'completed' | 'partial' | 'failed'
  answer: string
  citations: AgentCitation[]
  tool_calls: AgentToolCall[]
  warnings: string[]
  usage: { input_tokens: number; output_tokens: number; total_tokens: number }
  as_of: string
  model: { provider_id: string; label: string; model: string }
  latency_ms: number
}

export interface AgentRunSummary {
  run_id: string
  question: string
  status: string
  as_of: string | null
  created_at: string
  finished_at?: string | null
  model?: { provider_id?: string; label?: string; model?: string }
  tool_count?: number
  latency_ms?: number
}

export interface AgentMessage {
  seq: number
  role: string
  content: string
  tool?: string
  status?: string
  tool_calls?: Array<{ name: string; args: Record<string, unknown> }>
}

export interface AgentRunDetail {
  run: Record<string, unknown> & { run_id: string; question: string; status: string }
  messages: AgentMessage[]
  tool_calls: AgentToolCall[]
}

export const AGENT_STATUS_LABELS: Record<string, string> = {
  available: '可用',
  degraded: '降级',
  unavailable: '不可用',
  running: '分析中',
  completed: '已完成',
  partial: '部分完成',
  failed: '失败',
  cancelled: '已取消',
}

export const AGENT_TOOL_STATUS_LABELS: Record<string, string> = {
  ok: '正常',
  empty: '无数据',
  unavailable: '不可用',
  unsupported: '不支持',
  partial: '不完整',
  failed: '失败',
}

export const PROVIDER_TYPE_LABELS: Record<AgentProviderType, string> = {
  openai_compatible: 'OpenAI 兼容',
  ollama: 'Ollama 本地',
}

export function getAgentSettings(): Promise<AgentSettingsResponse> {
  return request<AgentSettingsResponse>('/agent/settings')
}

export function saveAgentSettings(payload: AgentSettingsPayload): Promise<{ status: string; settings: AgentSettings }> {
  return post('/agent/settings', payload)
}

export function testAgentSettings(providerId?: string): Promise<AgentTestResult> {
  return post('/agent/settings/test', providerId ? { provider_id: providerId } : {})
}

export function getAgentHealth(): Promise<AgentHealth> {
  return request<AgentHealth>('/agent/health')
}

export function chatWithAgent(
  question: string,
  options: { as_of?: string; security?: string; signal?: AbortSignal } = {},
): Promise<AgentChatResult> {
  return post('/agent/chat', {
    question,
    as_of: options.as_of || undefined,
    security: options.security || undefined,
  }, { signal: options.signal, timeoutMs: 180000 })
}

export function listAgentRuns(limit = 20): Promise<{ status: string; items: AgentRunSummary[] }> {
  return request('/agent/runs', { limit })
}

export function getAgentRun(runId: string): Promise<{ status: string } & AgentRunDetail> {
  return request('/agent/run', { run_id: runId })
}

export interface AgentStreamEvent {
  type: 'run_started' | 'tool_started' | 'tool_finished' | 'run_finished' | 'answer' | 'error'
  [key: string]: unknown
}

export async function streamAgent(
  question: string,
  options: { as_of?: string; security?: string; signal?: AbortSignal; onEvent: (event: AgentStreamEvent) => void },
): Promise<void> {
  const opts: RequestOptions = { signal: options.signal, timeoutMs: 240000 }
  await streamJson('/agent/stream', {
    question,
    as_of: options.as_of || undefined,
    security: options.security || undefined,
  }, event => options.onEvent(event as AgentStreamEvent), opts)
}


export interface FunnelAdvicePlan {
  basis: string
  entry_price: number | null
  entry_low: number | null
  entry_high: number | null
  stop_loss: number | null
  target_price: number | null
  rr_ratio: number | null
  position_pct: number | null
  risk_budget_pct: number
  executable_entry: number | null
  executable_stop: number | null
  executable_target: number | null
}

export interface FunnelAdviceReplayTrade {
  as_of: string
  entry_date: string
  entry: number
  exit_date: string
  exit: number
  return_pct: number
  result: string
}

export interface FunnelAdviceReplay {
  status: 'available' | 'insufficient_samples' | 'unavailable'
  samples: number
  win_rate_pct: number | null
  avg_return_pct: number | null
  best_pct: number | null
  worst_pct: number | null
  horizon_days: number
  min_samples: number
  entry_rule: string
  exit_rule: string
  note: string
  trades: FunnelAdviceReplayTrade[]
}

export interface FunnelAdviceCard {
  advice_version: string
  security_id: string
  name: string
  run_id: string
  as_of_date: string | null
  target_date: string | null
  run_status: string | null
  parameter_version?: string | null
  signal: string | null
  tier: 'buy' | 'watch' | 'avoid'
  tier_label: string
  tier_reasons: string[]
  scores: Record<string, number | null>
  close: number | null
  plan: FunnelAdvicePlan
  technical: Record<string, number | string | null>
  evidence: string[]
  risks: string[]
  data_quality: { news: string; intraday: string; note: string }
  disclaimer: string
  bars?: { snapshot_id: string; first_date: string; last_date: string; count: number }
  replay?: FunnelAdviceReplay
}

export interface FunnelAdviceResponse {
  status: string
  card: FunnelAdviceCard
  narrative: string | null
  narrative_status: 'unavailable' | 'generated' | 'cached' | 'failed'
  narrative_error: string | null
  narrative_run_id: string | null
}

export function getFunnelAdvice(
  security: string,
  options: { runId?: string; refresh?: boolean; replay?: boolean; signal?: AbortSignal } = {},
): Promise<FunnelAdviceResponse> {
  return request('/agent/advice', {
    security,
    run_id: options.runId,
    refresh: options.refresh ? 1 : undefined,
    replay: options.replay === false ? 0 : undefined,
  }, { signal: options.signal, timeoutMs: 90000 })
}

export function getFunnelAdviceReplay(
  security: string,
  horizon = 10,
  signal?: AbortSignal,
): Promise<{ status: string; security_id: string; replay: FunnelAdviceReplay }> {
  return request('/agent/advice/replay', { security, horizon }, { signal, timeoutMs: 60000 })
}
