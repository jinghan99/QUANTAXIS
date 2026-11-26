import { request } from '../../shared/api/client'

export interface SchedulerJob {
  id: string
  name: string
  args: unknown[]
  kwards: Record<string, unknown>
  coalesce: boolean
  nextruntime: string
}

export interface Readiness {
  status: string
  environment: string
  debug: boolean
  autoreload: boolean
  mongodb_server: [string, number]
  mongodb_database: string
  data_status: string
  counts: Record<string, number>
  scheduler_collection: string
}

export async function getSchedulerJobs(signal?: AbortSignal): Promise<SchedulerJob[]> {
  const payload = await request<{ res: SchedulerJob[] }>('/scheduler/query', undefined, { signal })
  return payload.res ?? []
}

export function getReadiness(signal?: AbortSignal): Promise<Readiness> {
  return request<Readiness>('/readiness', undefined, { signal })
}
