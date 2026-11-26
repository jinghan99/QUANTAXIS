import { getKline, type KlineResponse } from '../../api/market'
import { errorMessage } from '../api/client'

/** A QFQ snapshot with fewer bars than this is not useful for a K-line window. */
export const MIN_QFQ_BARS = 20

export interface KlineDisplayResponse extends KlineResponse {
  /** True when the visible candles are RAW because the QFQ snapshot was unusable. */
  display_fallback?: boolean
  /** Original QFQ response, retained so the UI can show its coverage interval. */
  qfq_snapshot?: KlineResponse | null
  /** Optional reason when QFQ or the RAW fallback failed. */
  fallback_error?: string
}

/**
 * Load a K-line window with an explicit, visible QFQ → RAW fallback.
 *
 * The default remains QFQ. RAW is only requested when the QFQ snapshot covers
 * almost none of the window (or QFQ is unavailable), and every fallback result
 * carries the original QFQ coverage so the page can label it instead of silently
 * pretending the data is adjusted.
 */
export async function loadKlineWithFallback(
  security: string,
  start: string,
  end: string,
  adjust: 'raw' | 'qfq',
  signal: AbortSignal,
  minQfqBars = MIN_QFQ_BARS,
): Promise<KlineDisplayResponse> {
  let primary: KlineResponse
  try {
    primary = await getKline(security, start, end, adjust, signal)
  } catch (cause) {
    if (adjust !== 'qfq' || signal.aborted) throw cause
    const raw = await getKline(security, start, end, 'raw', signal)
    return {
      ...raw,
      display_fallback: true,
      qfq_snapshot: null,
      fallback_error: errorMessage(cause),
    }
  }

  if (adjust !== 'qfq' || primary.coverage !== 'partial' || primary.rows >= minQfqBars) {
    return primary
  }

  try {
    const raw = await getKline(security, start, end, 'raw', signal)
    return { ...raw, display_fallback: true, qfq_snapshot: primary }
  } catch (cause) {
    if (signal.aborted) throw cause
    return { ...primary, fallback_error: errorMessage(cause) }
  }
}

export function fallbackWarning(data: KlineDisplayResponse | null | undefined): string {
  if (!data) return ''
  if (data.fallback_error) {
    return data.display_fallback
      ? `前复权快照不可用：${data.fallback_error}；当前显示不复权日线。`
      : `前复权快照不足，且不复权日线加载失败：${data.fallback_error}`
  }
  if (!data.display_fallback) return ''
  const qfq = data.qfq_snapshot
  const coverage = qfq?.snapshot_coverage
  const coverageText = coverage
    ? `${coverage.start} → ${coverage.end}（${qfq?.rows ?? 0} 根）`
    : '不可用'
  return `前复权快照仅覆盖 ${coverageText}，无法展示请求窗口；` +
    `当前 K 线已明确切换为不复权日线（${data.rows} 根，${data.first_date ?? '—'} → ${data.last_date ?? '—'}）。` +
    '前复权分析请先运行采集任务。'
}
