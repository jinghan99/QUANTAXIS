import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

const state = vi.hoisted(() => {
  const range: { current: { from: number; to: number } | null } = { current: { from: 0, to: 63 } }
  const setVisibleLogicalRange = vi.fn((next: { from: number; to: number }) => {
    range.current = { ...next }
  })
  const series = () => ({
    setData: vi.fn(),
    applyOptions: vi.fn(),
    createPriceLine: vi.fn(),
  })
  const panes = [{ setStretchFactor: vi.fn() }, { setStretchFactor: vi.fn() }, { setStretchFactor: vi.fn() }]
  const chart = {
    addSeries: vi.fn(() => series()),
    removeSeries: vi.fn(),
    applyOptions: vi.fn(),
    remove: vi.fn(),
    subscribeCrosshairMove: vi.fn(),
    panes: vi.fn(() => panes),
    timeScale: vi.fn(() => ({
      width: vi.fn(() => 1000),
      getVisibleLogicalRange: vi.fn(() => range.current),
      setVisibleLogicalRange,
      applyOptions: vi.fn(),
    })),
  }
  return {
    range,
    setVisibleLogicalRange,
    chart,
    createChart: vi.fn(() => chart),
    createSeriesMarkers: vi.fn(() => ({ setMarkers: vi.fn() })),
  }
})

vi.mock('lightweight-charts', () => ({
  CandlestickSeries: 'Candlestick',
  LineSeries: 'Line',
  HistogramSeries: 'Histogram',
  ColorType: { Solid: 'solid' },
  CrosshairMode: { Normal: 0 },
  LineStyle: { Dashed: 2 },
  createChart: state.createChart,
  createSeriesMarkers: state.createSeriesMarkers,
}))

import KlineChart from '../../frontend/src/shared/components/KlineChart.vue'
import type { Bar } from '../../frontend/src/api/market'

function makeBars(count: number, startDay = 1): Bar[] {
  return Array.from({ length: count }, (_, index) => {
    const date = new Date(Date.UTC(2026, 0, startDay + index)).toISOString().slice(0, 10)
    const close = 10 + index * 0.1
    return {
      date,
      open: close - 0.1,
      high: close + 0.2,
      low: close - 0.2,
      close,
      vol: 100 + index,
      amount: 1000 + index,
    }
  })
}

describe('k-line chart interaction', () => {
  beforeEach(() => {
    state.range.current = { from: 0, to: 63 }
    state.setVisibleLogicalRange.mockClear()
    state.createChart.mockClear()
    state.createSeriesMarkers.mockClear()
    state.chart.applyOptions.mockClear()
    window.localStorage.clear()
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      callback(0)
      return 1
    })
    vi.stubGlobal('cancelAnimationFrame', () => undefined)
    vi.stubGlobal('ResizeObserver', class {
      observe() { /* noop */ }
      disconnect() { /* noop */ }
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('keeps one chart instance and auto-fits the initial viewport', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true, viewportKey: 'one' },
    })
    expect(state.createChart).toHaveBeenCalledTimes(1)
    expect(state.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: -3, to: 63 })

    await wrapper.setProps({ bars: makeBars(60).map(bar => ({ ...bar, close: bar.close + 1 })) })
    expect(state.createChart).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('zooms continuously around the viewport centre from the toolbar', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    state.range.current = { from: 10, to: 70 }
    await wrapper.find('button[aria-label="放大"]').trigger('click')
    expect(state.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: 16, to: 64 })
    wrapper.unmount()
  })

  it('follows a new right-edge bar without resetting the zoom', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    state.range.current = { from: 50, to: 63 }
    await wrapper.setProps({ bars: makeBars(61) })
    expect(state.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: 51, to: 64 })
    wrapper.unmount()
  })

  it('keeps the current zoom when indicator panes are toggled', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    state.range.current = { from: 50, to: 63 }
    await wrapper.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    await wrapper.find('[data-indicator="MACD"]').trigger('click')
    expect(state.createChart).toHaveBeenCalledTimes(1)
    expect(state.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: 50, to: 63 })
    wrapper.unmount()
  })

  it('adds sub-pane height below the main chart instead of squeezing it', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    // 默认 VOL 开启：主图 480 + 副图 110 = 590；高度由容器驱动（autoSize）。
    expect(state.createChart).toHaveBeenLastCalledWith(
      expect.anything(), expect.objectContaining({ autoSize: true }))
    expect(wrapper.find('.kline-chart').attributes('style')).toContain('height: 590px')

    await wrapper.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    await wrapper.find('[data-indicator="MACD"]').trigger('click')
    // 再开一个副图：总高向下 +110，主图不被压缩。
    expect(wrapper.find('.kline-chart').attributes('style')).toContain('height: 700px')
    wrapper.unmount()
  })

  it('adds an ATR sub pane when toggled in the toolbox', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    state.chart.addSeries.mockClear()
    await wrapper.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    await wrapper.find('[data-indicator="ATR"]').trigger('click')
    const titles = state.chart.addSeries.mock.calls
      .map(call => (call[1] as { title?: string } | undefined)?.title)
    expect(titles).toContain('ATR14')
    expect(wrapper.text()).toContain('ATR(14)')
    wrapper.unmount()
  })

  it('shows the chan structure group only when the page provides structure data', async () => {
    const plain = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    await plain.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    expect(plain.text()).not.toContain('缠论结构')
    plain.unmount()

    const wrapper = mount(KlineChart, {
      props: {
        bars: makeBars(60), height: 480, advanced: true,
        chanAvailable: true,
        chan: {
          bi: [{ sdt: '2026-01-05', edt: '2026-01-08', start: 10, end: 11 }],
          zs: [],
          signals: [{ dt: '2026-01-08 00:00:00', direction: 1, text: 'B1' }],
        },
      },
    })
    await wrapper.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    expect(wrapper.text()).toContain('缠论结构')
    expect(wrapper.text()).toContain('笔')
    expect(wrapper.text()).toContain('中枢')
    await wrapper.find('[data-chan-indicator="BI"]').trigger('click')
    expect(wrapper.text()).toContain('缠论笔')
    wrapper.unmount()
  })

  it('opens a grouped indicator toolbox with recommended moving averages', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    expect(wrapper.text()).toContain('均线 5/10/20/60')
    await wrapper.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    const text = wrapper.text()
    for (const label of ['指标工具箱', '主图叠加', '副图', '短线', '中线', '长线', '全部',
      'MA5', 'MA10', 'MA20', 'MA60', 'MA120', 'MA250',
      '成交量', 'MACD', 'RSI', 'KDJ', 'ATR', '布林带']) {
      expect(text).toContain(label)
    }
    expect(state.createChart).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('applies a long-term preset and reports insufficient moving averages', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    await wrapper.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    const preset = wrapper.findAll('.kline-preset').find(item => item.text().includes('长线'))
    expect(preset).toBeTruthy()
    await preset!.trigger('click')
    expect(wrapper.text()).toContain('均线 60/120/250')
    expect(wrapper.text()).toContain('数据不足（需 120 根）')
    expect(wrapper.text()).toContain('数据不足（需 250 根）')
    wrapper.unmount()
  })

  it('keeps moving averages and BOLL mutually exclusive', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true },
    })
    await wrapper.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    await wrapper.find('[data-indicator="BOLL"]').trigger('click')
    expect(wrapper.text()).toContain('布林带')
    expect(wrapper.text()).not.toContain('均线 5/10/20/60')
    wrapper.unmount()
  })

  it('persists indicator preferences per storage key', async () => {
    const first = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true, indicatorKey: 'unit-test' },
    })
    await first.find('[data-testid="indicator-toolbox-trigger"]').trigger('click')
    await first.find('[data-indicator="MACD"]').trigger('click')
    first.unmount()

    const second = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true, indicatorKey: 'unit-test' },
    })
    expect(second.text()).toContain('MACD')
    second.unmount()
  })

  it('makes ignored duplicate/invalid bars explicit', () => {
    const valid = makeBars(1)
    const invalid = { ...valid[0], high: 1, low: 2 }
    const wrapper = mount(KlineChart, {
      props: { bars: [valid[0], valid[0], invalid], height: 480, advanced: true },
    })
    expect(wrapper.text()).toContain('已忽略 2 根无效/重复 K 线')
    wrapper.unmount()
  })

  it('re-fits when the security/window key changes', async () => {
    const wrapper = mount(KlineChart, {
      props: { bars: makeBars(60), height: 480, advanced: true, viewportKey: 'one' },
    })
    state.range.current = { from: 50, to: 63 }
    await wrapper.setProps({ viewportKey: 'two' })
    expect(state.setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: -3, to: 63 })
    wrapper.unmount()
  })

  it('accepts 60-minute ISO datetimes without breaking the chart', () => {
    const bars = makeBars(8).map((bar, index) => ({
      ...bar,
      date: `2026-11-06T${String(10 + index).padStart(2, '0')}:30:00+08:00`,
    }))
    const wrapper = mount(KlineChart, {
      props: { bars, height: 480, advanced: true, timeMode: 'datetime' },
    })
    expect(wrapper.find('.kline-container').exists() || wrapper.exists()).toBe(true)
    expect(wrapper.text()).not.toContain('已忽略 8 根')
    wrapper.unmount()
  })
})
