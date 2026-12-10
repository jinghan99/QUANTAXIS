import { post, request } from '../../shared/api/client'

export type TaskStatus =
  | 'queued'
  | 'running'
  | 'completed'
  | 'partial'
  | 'failed'
  | 'cancelled'
  | 'unsupported'
  | 'interrupted'

export type CollectionPeriod = 'day' | 'week' | '60min' | '30min' | '15min' | '5min' | '1min'

export interface CollectionTask {
  _id: string
  task_id: string
  status: TaskStatus
  phase: string
  parameters: {
    start_date: string
    end_date: string
    securities: string[] | null
    mode: string
    period?: CollectionPeriod
    scope?: 'all' | 'specified'
    source_mode?: string
  }
  created_at: string
  updated_at: string
  finished_at?: string
  processed: number
  total: number
  succeeded: number
  failed: number
  validation_status?: string | null
  reasons?: string[]
  error?: string
  coverage?: Record<string, unknown>
  current_security?: string
  repair_of?: string | null
}

export interface TaskItem {
  security_id: string
  market: string
  code: string
  status?: string
  phase?: string
  rows?: number
  validation_status?: string
  error?: string
  error_type?: string
  anchor?: string
  updated_at?: string
}

export interface TaskPage {
  task_id: string
  offset: number
  limit: number
  items: TaskItem[]
}

export interface CollectionLevelOverview {
  collection: string
  label: string
  level: string
  status: 'available' | 'empty' | 'not_collected' | 'unavailable'
  documents: number
  securities: number
  min_date: string | null
  max_date: string | null
  markets: Record<string, number>
  source: string
  error?: string
}

export interface CollectionOverview {
  status: string
  items: CollectionLevelOverview[]
  generated_at: string
  notes?: string[]
}

export function getCollectionOverview(signal?: AbortSignal): Promise<CollectionOverview> {
  // 该端点聚合多个集合的规模信息，冷缓存下首次调用可达数秒，单独放宽到 30s；
  // 后端已把百万级集合的逐周期计数移出请求路径。
  return request<CollectionOverview>('/data/collection/overview', undefined,
    { signal, timeoutMs: 30000 })
}

export async function getCollectionTasks(limit = 50, signal?: AbortSignal): Promise<CollectionTask[]> {
  const payload = await request<{ tasks: CollectionTask[] }>('/data/collection/tasks', { limit }, { signal })
  return payload.tasks ?? []
}

export function getCollectionTask(taskId: string, signal?: AbortSignal): Promise<CollectionTask> {
  return request<CollectionTask>(`/data/collection/tasks/${taskId}`, undefined, { signal })
}

export function getCollectionItems(
  taskId: string,
  offset = 0,
  limit = 100,
  signal?: AbortSignal,
): Promise<TaskPage> {
  return request<TaskPage>(`/data/collection/tasks/${taskId}/items`, { offset, limit }, { signal })
}


export interface CollectionRequest {
  start_date: string
  end_date: string
  mode: 'full' | 'incremental'
  period?: CollectionPeriod
  source_mode?: 'tdx_protocol' | 'tdx_archive'
  /** all = server resolves the collected universe; specified = explicit list. */
  scope?: 'all' | 'specified'
  securities?: string[]
}

export function createCollectionTask(body: CollectionRequest, signal?: AbortSignal): Promise<CollectionTask> {
  return post<CollectionTask>('/data/collection/tasks', body, { signal, timeoutMs: 30000 })
}

export type FunnelJobKind = 'board' | 'benchmark' | 'financial'

export interface FunnelJobRun {
  task_id: string
  kind: FunnelJobKind
  status: string
  as_of_date?: string | null
  source?: string | null
  count: number
  count_label: string
  created_at?: string | null
  error?: string | null
}

export async function getFunnelJobRuns(kind: FunnelJobKind, signal?: AbortSignal): Promise<FunnelJobRun[]> {
  const payload = await request<{ items: FunnelJobRun[] }>('/desk/funnel-jobs', { kind, limit: 20 }, { signal })
  return payload.items ?? []
}

export function runFunnelJob(kind: FunnelJobKind, signal?: AbortSignal): Promise<Record<string, unknown>> {
  return post('/desk/funnel-jobs', { kind }, { signal, timeoutMs: 200000 })
}


export function repairCollectionTask(taskId: string, signal?: AbortSignal): Promise<CollectionTask> {
  return post<CollectionTask>(`/data/collection/tasks/${taskId}/repair`, {}, { signal, timeoutMs: 30000 })
}
