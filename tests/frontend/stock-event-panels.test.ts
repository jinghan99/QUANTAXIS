import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'

const api = vi.hoisted(() => ({
  getStockSignals: vi.fn(),
  getChart: vi.fn(),
}))

vi.mock('../../frontend/src/api/strategies/funnel', () => ({
  getStockSignals: api.getStockSignals,
}))

vi.mock('../../frontend/src/api/strategies/vpa', () => ({
  getChart: api.getChart,
}))

import StockEventPanels from '../../frontend/src/components/market/StockEventPanels.vue'
import { ApiError } from '../../frontend/src/shared/api/client'

const global = { plugins: [ElementPlus] }

function mountPanels() {
  return mount(StockEventPanels, {
    props: { security: 'SZ:300390', start: '2026-08-07', end: '2026-11-05' },
    global,
  })
}

describe('stock event panels', () => {
  beforeEach(() => {
    api.getStockSignals.mockReset()
    api.getChart.mockReset()
  })

  it('renders the funnel timeline and VPA event log', async () => {
    api.getStockSignals.mockResolvedValue([{
      run_id: 'run-123456789', as_of_date: '2026-11-03', signal: 'watch',
      sector: '锂矿', run_status: 'partial', scores: { total: 54.48 },
    }])
    api.getChart.mockResolvedValue({
      security_id: 'SZ:300390', snapshot_id: 'snapshot-123456',
      analysis: {
        status: 'partial',
        events: [{
          event_id: 'event-1', kind: 'uptrend_volume_divergence', direction: 'bearish',
          observed_on: '2026-10-28', confirmed_on: '2026-10-29', status: 'confirmed',
          reference: 'ch04.anomaly', evidence: { relative_volume: 1.25 },
        }],
        outlook: {
          alerts: {
            items: [{
              alert_id: 'alert-1', kind: 'distribution_warning', severity: 'warning',
              direction: 'bearish', status: 'observed', observed_on: '2026-10-27',
              message: '放量滞涨警示', action: '观察价格与成交量是否延续',
            }],
          },
        },
      },
    })

    const wrapper = mountPanels()
    await flushPromises()

    expect(wrapper.text()).toContain('漏斗时间轴')
    expect(wrapper.text()).toContain('观察')
    expect(wrapper.text()).toContain('54.48')
    expect(wrapper.text()).toContain('VPA 事件日志')
    expect(wrapper.text()).toContain('上涨量价背离')
    expect(wrapper.text()).toContain('放量滞涨警示')
    expect(wrapper.text()).toContain('快照 snapshot')
    expect(api.getChart).toHaveBeenCalledWith(expect.objectContaining({
      security_id: 'SZ:300390',
      start_date: '2025-11-05',
      end_date: '2026-11-05',
    }), expect.anything())

    await wrapper.find('.timeline-card').trigger('click')
    expect(wrapper.emitted('open-funnel-run')).toEqual([['run-123456789']])
  })

  it('keeps empty states explicit for both sources', async () => {
    api.getStockSignals.mockResolvedValue([])
    api.getChart.mockResolvedValue({
      security_id: 'SZ:300390',
      analysis: { status: 'partial', events: [], outlook: { alerts: { items: [] } } },
    })

    const wrapper = mountPanels()
    await flushPromises()

    expect(wrapper.text()).toContain('该证券暂无漏斗历史')
    expect(wrapper.text()).toContain('当前分析窗口没有 VPA 事件')
  })

  it('treats a reported unavailable analysis as an explicit VPA error', async () => {
    api.getStockSignals.mockResolvedValue([])
    api.getChart.mockResolvedValue({
      security_id: 'SH:600000', status: 'unavailable',
      analysis: { status: 'unavailable', events: [], outlook: null },
    })

    const wrapper = mountPanels()
    await flushPromises()

    expect(wrapper.text()).toContain('VPA 量价分析不可用')
    expect(wrapper.text()).toContain('至少 120 根已完成 K 线')
    expect(wrapper.text()).not.toContain('当前分析窗口没有 VPA 事件')
  })

  it('shows an actionable VPA explanation instead of pretending there are no events', async () => {
    api.getStockSignals.mockRejectedValue(new ApiError('服务暂不可用', 503))
    api.getChart.mockRejectedValue(new ApiError('HTTP 422 Unprocessable Entity', 422))

    const wrapper = mountPanels()
    await flushPromises()

    expect(wrapper.text()).toContain('服务暂不可用')
    expect(wrapper.text()).toContain('VPA 量价分析不可用')
    expect(wrapper.text()).toContain('至少 120 根已完成 K 线')
  })
})
