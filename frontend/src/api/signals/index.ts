/** 信号消息中心接口：驾驶舱消息流 + 系统状态里的信号管理。 */
import { post, request } from '../../shared/api/client'

export type SignalChannel = 'chan' | 'vpa' | 'risk' | 'funnel'
export type SignalScope = 'position' | 'watchlist' | 'other'
export type SignalSeverity = 'info' | 'warning' | 'critical'

export interface SignalMessage {
  message_id: string
  channel: SignalChannel
  channel_label: string
  signal_type: string
  signal_label: string
  severity: SignalSeverity
  direction: string
  scope: SignalScope
  scope_label: string
  security_id: string
  name: string
  as_of: string
  observed_on: string | null
  confirmed_on: string | null
  signal_date: string
  title: string
  summary: string
  metrics: Record<string, unknown>
  link: string
  source: Record<string, unknown>
  rule_version: string
  created_at?: string
  updated_at?: string
  delivered_at?: string
  read_at: string | null
}

export interface SignalSource {
  source: SignalChannel | string
  label: string
  status: string
  as_of: string | null
  scanned: number
  messages: number
  notes: string[]
}

export interface SignalDelivery {
  delivery_id: string
  environment: string
  trigger: 'manual' | 'schedule' | string
  status: string
  as_of: string
  scopes: SignalScope[]
  counts: Record<string, number> & { by_channel?: Record<string, number> }
  sources: SignalSource[]
  notes: string[]
  settings_hash?: string
  rule_version?: string
  started_at: string
  finished_at: string
  duration_ms: number
  dry_run: boolean
}

export interface SignalFeed {
  status: string
  environment: string
  items: SignalMessage[]
  total: number
  unread: number
  total_all: number
  limit: number
  offset: number
  channel: string
  scope: string
  severity_min: string
  unread_only: boolean
  summary: {
    total: number
    unread: number
    by_channel: Record<string, number>
    by_scope: Record<string, number>
  }
  display_filter?: { severity_min: string; types: number; scopes: string[] }
  latest_delivery: SignalDelivery | null
}

export interface SignalChannelSetting {
  enabled: boolean
  types: Record<string, boolean>
  params: Record<string, number | string>
}

export interface SignalSettings {
  channels: Record<string, SignalChannelSetting>
  scopes: Record<string, boolean>
  severity_min: string
  environment?: string
  updated_at?: string | null
  updated_by?: string | null
}

export interface SignalOptionItem {
  value: string
  label: string
}

export interface SignalParamSpec {
  label: string
  type: 'int' | 'float' | 'choice'
  min?: number
  max?: number
  choices?: string[]
  default?: number | string
}

export interface SignalChannelOption {
  label: string
  description: string
  types: SignalOptionItem[]
  params: Record<string, SignalParamSpec>
}

export interface SignalOptions {
  channels: Record<string, SignalChannelOption>
  scopes: SignalOptionItem[]
  severities: SignalOptionItem[]
}

export interface SignalOtherScope {
  vpa_as_of: string | null
  vpa_directional: number
  funnel_as_of: string | null
  funnel_candidates: number
  note: string
}

export interface SignalScopeCounts {
  position: number
  watchlist: number
  other: SignalOtherScope | null
  notes: string[]
}

export interface SignalSettingsPayload {
  status: string
  environment: string
  settings: SignalSettings
  options: SignalOptions
  scope_counts: SignalScopeCounts
}

export interface SignalFeedQuery {
  limit?: number
  offset?: number
  channel?: string
  scope?: string
  unread?: boolean
  severity_min?: string
}

export async function getSignalFeed(
  query: SignalFeedQuery = {},
  signal?: AbortSignal,
): Promise<SignalFeed> {
  return request<SignalFeed>('/signals/messages', {
    limit: query.limit ?? 20,
    offset: query.offset ?? 0,
    channel: query.channel ?? 'all',
    scope: query.scope ?? 'all',
    severity_min: query.severity_min ?? 'info',
    unread: query.unread ? 1 : 0,
  }, { signal })
}

export function getSignalSettings(signal?: AbortSignal): Promise<SignalSettingsPayload> {
  return request<SignalSettingsPayload>('/signals/settings', undefined, { signal })
}

export function saveSignalSettings(
  settings: Partial<SignalSettings>,
): Promise<{ status: string; settings: SignalSettings }> {
  return post('/signals/settings', settings)
}

export function refreshSignals(
  payload: { trigger?: 'manual' | 'schedule'; scopes?: SignalScope[]; dry_run?: boolean } = {},
): Promise<SignalDelivery> {
  return post<SignalDelivery>('/signals/refresh', { trigger: 'manual', ...payload },
    { timeoutMs: 300000 })
}

export function markSignalsRead(
  payload: { message_ids?: string[]; all?: boolean },
): Promise<{ status: string; updated: number }> {
  return post('/signals/read', payload)
}
