import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import SecurityDrawer from '../../frontend/src/components/strategies/chan/SecurityDrawer.vue'
import {
  HIGHER_LEVEL, ZONE_OVERLAY_COLORS, snapToBar,
} from '../../frontend/src/components/strategies/chan/chanZones'
import { CHAN_FREQS, normalizeSecurityId } from '../../frontend/src/api/strategies/chan'
import { resolveSecurityName } from '../../frontend/src/api/market'
import { macd, movingAverage, volumes } from '../../frontend/src/components/strategies/chan/chanIndicators'
import {
  TICK_DAY, TICK_MONTH, TICK_TIME, TICK_YEAR, axisModeOf, formatCrosshair, formatTick,
} from '../../frontend/src/components/strategies/chan/chanTimeAxis'

afterEach(() => {
  document.body.innerHTML = ''
})

describe('chan 中枢叠加的跨级别对齐', () => {
  const bars = [
    '2024-01-02 00:00:00', '2024-01-05 00:00:00', '2024-03-29 00:00:00',
    '2024-04-01 00:00:00', '2024-06-28 00:00:00',
  ]

  it('精确命中时原样返回', () => {
    expect(snapToBar('2024-01-05', bars)).toBe('2024-01-05 00:00:00')
  })

  it('周/月线日期不在主图时吸附到最近的更早 bar', () => {
    // 2024-02-15 不在日线样本里 → 吸附到 2024-01-05？不：应吸附到 <= 该日的最后一根
    expect(snapToBar('2024-02-15', bars)).toBe('2024-01-05 00:00:00')
    expect(snapToBar('2024-03-31', bars)).toBe('2024-03-29 00:00:00')
  })

  it('早于第一根时取第一根，晚于最后一根时取最后一根', () => {
    expect(snapToBar('2023-12-01', bars)).toBe('2024-01-02 00:00:00')
    expect(snapToBar('2025-01-01', bars)).toBe('2024-06-28 00:00:00')
  })

  it('空输入返回 null（不得画出无边界的框）', () => {
    expect(snapToBar('', bars)).toBeNull()
    expect(snapToBar('2024-01-02', [])).toBeNull()
  })

  it('带时间的日期只按自然日比较', () => {
    expect(snapToBar('2024-03-29 15:00:00', bars)).toBe('2024-03-29 00:00:00')
  })

  it('分钟级 bar 保留时分秒，避免 timeToCoordinate 找不到时间点', () => {
    const intraday = ['2026-09-01 10:30:00', '2026-09-01 11:30:00', '2026-09-01 14:00:00']
    // 起点取当日第一根，终点取当日最后一根
    expect(snapToBar('2026-09-01', intraday, 'start')).toBe('2026-09-01 10:30:00')
    expect(snapToBar('2026-09-01', intraday, 'end')).toBe('2026-09-01 14:00:00')
    expect(snapToBar('2026-09-02', intraday, 'end')).toBe('2026-09-01 14:00:00')
    expect(snapToBar('2026-08-31', intraday, 'start')).toBe('2026-09-01 10:30:00')
  })
})

describe('chan 级别阶梯', () => {
  it('只有更高级别可叠加', () => {
    expect(HIGHER_LEVEL['60m']).toEqual(['D', 'W', 'M'])
    expect(HIGHER_LEVEL.D).toEqual(['W', 'M'])
    expect(HIGHER_LEVEL.W).toEqual(['M'])
    expect(HIGHER_LEVEL.M).toEqual([])
  })

  it('叠加色与主图中枢（紫色）不同', () => {
    expect(ZONE_OVERLAY_COLORS.W).not.toBe(ZONE_OVERLAY_COLORS.M)
    expect(ZONE_OVERLAY_COLORS.W.toLowerCase()).not.toContain('123, 97, 255')
  })

  it('级别清单覆盖 60m/D/W/M 且分钟级标注数据起点', () => {
    expect(CHAN_FREQS.map(f => f.value)).toEqual(['60m', 'D', 'W', 'M'])
    expect(CHAN_FREQS[0].hint).toContain('2026-09')
  })

  it('证券代码归一化兼容 VPA/持仓的冒号格式', () => {
    expect(normalizeSecurityId('SH:600000')).toBe('SH600000')
    expect(normalizeSecurityId('600000')).toBe('SH600000')
    expect(normalizeSecurityId('000001')).toBe('SZ000001')
    expect(normalizeSecurityId('830799')).toBe('BJ830799')
  })
})

describe('chan 快捷入口抽屉', () => {
  function mountDrawer(overrides: Record<string, unknown> = {}) {
    return mount(SecurityDrawer, {
      props: {
        modelValue: true,
        hot: {
          status: 'available',
          meta: {
            schema_version: 1, as_of: '2026-11-09', state: 'available',
            scope: { kind: 'turnover', days: 20, requested: 40, resolved: 40 },
            covered: 40, failed: 0, window: 10, basis: 'bi', params_hash: 'x',
            elapsed_ms: 2000, notes: ['日线原始价'],
          },
          items: [{
            security_id: 'SH600000', name: '浦发银行', signal_type: 'B1', direction: 1,
            dt: '2026-11-06 00:00:00', dt_confirm: '2026-11-09 00:00:00',
            price_trigger: 10, price_invalidate: 9.5, strength: 0.6, grade: 'normal',
            uid: 'u1', last_close: 10.1, last_dt: '2026-11-09 00:00:00', bars: 240,
            state: 'available',
          }],
        },
        vpaHot: [{
          security_id: 'SH:600000', name: '浦发银行', position_operations: 7,
          last_position_at: '2026-11-05T00:00:00+00:00', views: 30,
          last_viewed_at: '2026-11-10T00:00:00+00:00', last_activity_at: '2026-11-10T00:00:00+00:00',
          models: ['backtest'], latest_date: '2026-11-10', latest_close: 10.2, score: 11.6,
        }],
        vpaHotLoading: false, vpaHotError: null,
        hotLoading: false, hotError: null,
        watchlist: [{
          security_id: 'SZ300750', name: '宁德时代', note: '核心', source: 'user',
          created_at: '2026-11-01T00:00:00+00:00', updated_at: '2026-11-02T00:00:00+00:00',
        }],
        watchLoading: false, watchError: null,
        positions: [{ security_id: 'SH:601899', name: '紫金矿业', quantity: 1000, float_profit: 25.5 }],
        positionLoading: false, positionError: null,
        activeSecurity: 'SH600000',
        ...overrides,
      },
      global: { plugins: [ElementPlus] },
      attachTo: document.body,
    })
  }

  it('展示热门/自选/持仓三类入口', async () => {
    mountDrawer()
    await new Promise(resolve => setTimeout(resolve, 0))
    const text = document.body.textContent || ''
    expect(text).toContain('股票快捷入口')
    expect(text).toContain('浦发银行')
    expect(text).toContain('热门 1')
    expect(text).toContain('缠论信号 1')
    expect(text).toContain('自选 1')
    expect(text).toContain('持仓 1')
  })

  it('点击热门项发出归一化后的代码', async () => {
    const wrapper = mountDrawer()
    await new Promise(resolve => setTimeout(resolve, 0))
    const picks = Array.from(document.querySelectorAll('.pick')) as HTMLElement[]
    expect(picks.length).toBeGreaterThan(0)
    picks[0].click()
    await wrapper.vm.$nextTick()
    expect(wrapper.emitted('select')?.[0]).toEqual(['SH600000'])
  })

  it('无持仓时给出明确空态', async () => {
    mountDrawer({ positions: [] })
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(document.body.textContent).toContain('持仓 0')
  })
})

describe('时间轴中文与级别粒度', () => {
  it('日线按天：年/月/日刻度分别显示', () => {
    expect(formatTick('2026-11-11', TICK_YEAR, 'date')).toBe('2026年')
    expect(formatTick('2026-11-11', TICK_MONTH, 'date')).toBe('11月')
    expect(formatTick('2026-11-11', TICK_DAY, 'date')).toBe('11月11日')
  })

  it('60 分钟按分钟：日期+时分', () => {
    expect(formatTick('2026-11-11 10:30', TICK_DAY, 'datetime')).toBe('11月11日')
    expect(formatTick('2026-11-11 10:30', TICK_TIME, 'datetime')).toBe('10:30')
    const ts = Math.floor(Date.parse('2026-11-11T14:00') / 1000)
    expect(formatTick(ts, TICK_TIME, 'datetime')).toBe('14:00')
  })

  it('月线按月：月刻度显示月份，日为月', () => {
    expect(formatTick('2026-11-30', TICK_MONTH, 'month')).toBe('11月')
    expect(formatTick('2026-11-30', TICK_DAY, 'month')).toBe('11月')
  })

  it('十字光标显示完整中文日期，分钟级带时分', () => {
    expect(formatCrosshair('2026-11-11', 'date')).toBe('2026年11月11日')
    expect(formatCrosshair('2026-11-11 10:30:00', 'datetime')).toBe('2026年11月11日 10:30')
    expect(formatCrosshair('2026-11-30', 'month')).toBe('2026年11月')
  })

  it('级别 → 粒度映射', () => {
    expect(axisModeOf('60m')).toBe('datetime')
    expect(axisModeOf('D')).toBe('date')
    expect(axisModeOf('W')).toBe('date')
    expect(axisModeOf('M')).toBe('month')
  })

  it('未知时间返回空串，不抛错', () => {
    expect(formatTick('not-a-date', TICK_DAY, 'date')).toBe('')
    expect(formatCrosshair(undefined, 'date')).toBe('')
  })
})

describe('证券名称解析', () => {
  it('裸代码格式也能匹配后端的冒号格式', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      securities: [{ security_id: 'SH:600000', market: 'SH', code: '600000', name: '浦发银行' }],
      count: 1, query: '600000', limit: 10,
    }), { status: 200 })))
    const name = await resolveSecurityName('SH600000')
    expect(name).toBe('浦发银行')
    vi.unstubAllGlobals()
  })
})

describe('MA 与副图指标', () => {
  const bars = Array.from({ length: 30 }, (_, i) => ({
    dt: `2026-01-${String(i + 1).padStart(2, '0')} 00:00:00`,
    open: 10, high: 10, low: 10, close: 10 + i, vol: 100 + i,
  }))

  it('MA 前 period-1 根不出值，之后为算术均值', () => {
    const ma5 = movingAverage(bars, 5)
    expect(ma5.length).toBe(bars.length - 4)
    expect(ma5[0].index).toBe(4)
    expect(ma5[0].value).toBeCloseTo((10 + 11 + 12 + 13 + 14) / 5, 6)
    expect(ma5[ma5.length - 1].value).toBeCloseTo((35 + 36 + 37 + 38 + 39) / 5, 6)
  })

  it('数据不足 period 时返回空数组，不补 0', () => {
    expect(movingAverage(bars.slice(0, 3), 5)).toEqual([])
  })

  it('MACD 柱 = (DIF-DEA)*2，长度与 bar 一致', () => {
    const m = macd(bars)
    expect(m.dif.length).toBe(bars.length)
    expect(m.hist.length).toBe(bars.length)
    const i = bars.length - 1
    expect(m.hist[i].value).toBeCloseTo((m.dif[i].value - m.dea[i].value) * 2, 8)
  })

  it('MACD 数据不足 slow 周期时返回空序列', () => {
    const m = macd(bars.slice(0, 10))
    expect(m.dif).toEqual([])
    expect(m.hist).toEqual([])
  })

  it('成交量序列按 bar 原样输出', () => {
    const vol = volumes(bars)
    expect(vol.length).toBe(bars.length)
    expect(vol[0].value).toBe(100)
  })
})
