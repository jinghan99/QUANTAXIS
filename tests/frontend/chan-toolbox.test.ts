import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import ChanToolbox from '../../frontend/src/components/strategies/chan/ChanToolbox.vue'
import {
  CHAN_MA_OPTIONS, CHAN_PREFERENCES_VERSION, DEFAULT_CHAN_PREFERENCES,
  activeCount, parseChanPreferences, periodAvailable, presetActive, serializeChanPreferences,
  MA_PRESETS, type ChanIndicatorPreferences,
} from '../../frontend/src/components/strategies/chan/chanIndicatorCatalog'

const store = new Map<string, string>()
beforeEach(() => {
  store.clear()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v) },
      removeItem: (k: string) => { store.delete(k) },
    },
  })
})

describe('缠论指标目录', () => {
  it('默认与整改前一致：笔/中枢/买卖点 + 周线中枢 + MA20/60 + 量 + MACD', () => {
    const d = DEFAULT_CHAN_PREFERENCES
    expect(d.bi).toBe(true)
    expect(d.zs).toBe(true)
    expect(d.signals).toBe(true)
    expect(d.fx).toBe(false)
    expect(d.xd).toBe(false)
    expect(d.overlayW).toBe(true)
    expect(d.overlayM).toBe(false)
    expect(d.maPeriods).toEqual([20, 60])
    expect(d.subs).toEqual(['VOL', 'MACD'])
  })

  it('版本不符回退默认', () => {
    const old = JSON.stringify({ ...DEFAULT_CHAN_PREFERENCES, version: 1, bi: false })
    expect(parseChanPreferences(old).bi).toBe(DEFAULT_CHAN_PREFERENCES.bi)
  })

  it('损坏 JSON 回退默认', () => {
    expect(parseChanPreferences('{bad').maPeriods).toEqual(DEFAULT_CHAN_PREFERENCES.maPeriods)
  })

  it('非法均线周期被丢弃并去重排序', () => {
    const raw = JSON.stringify({
      ...DEFAULT_CHAN_PREFERENCES,
      maPeriods: [60, 60, 7, 5, 'x', 20],
      subs: ['MACD', 'RSI'],
    })
    const parsed = parseChanPreferences(raw)
    expect(parsed.maPeriods).toEqual([5, 20, 60])
    expect(parsed.subs).toEqual(['MACD'])
  })

  it('非法布尔值回退默认', () => {
    const raw = JSON.stringify({ ...DEFAULT_CHAN_PREFERENCES, bi: 'yes' })
    expect(parseChanPreferences(raw).bi).toBe(DEFAULT_CHAN_PREFERENCES.bi)
  })

  it('序列化后可原样解析', () => {
    const prefs: ChanIndicatorPreferences = {
      ...DEFAULT_CHAN_PREFERENCES, maPeriods: [5, 20], subs: ['MACD'], overlayM: true,
    }
    expect(parseChanPreferences(serializeChanPreferences(prefs))).toEqual(prefs)
    expect(JSON.parse(serializeChanPreferences(prefs)).version).toBe(CHAN_PREFERENCES_VERSION)
  })

  it('均线预设匹配与数据不足判断', () => {
    expect(presetActive([5, 10, 20], MA_PRESETS[0])).toBe(true)
    expect(presetActive([10, 5, 20], MA_PRESETS[0])).toBe(true)
    expect(presetActive([20, 60], MA_PRESETS[0])).toBe(false)
    expect(periodAvailable(60, 100)).toBe(true)
    expect(periodAvailable(250, 100)).toBe(false)
    expect(CHAN_MA_OPTIONS).toContain(250)
  })

  it('角标计数包含结构/均线/副图', () => {
    expect(activeCount(DEFAULT_CHAN_PREFERENCES)).toBe(3 + 2 + 2 + 1) // 3 flags + 2 MA + 2 subs + overlayW
  })
})

describe('ChanToolbox 交互', () => {
  function mountToolbox(prefs: ChanIndicatorPreferences = { ...DEFAULT_CHAN_PREFERENCES }) {
    return mount(ChanToolbox, {
      props: { modelValue: prefs, barCount: 300, overlayOptions: ['W', 'M'] },
      global: { plugins: [ElementPlus] },
    })
  }

  it('打开后展示四个分组与角标', async () => {
    const wrapper = mountToolbox()
    await wrapper.find('.chan-toolbox-trigger').trigger('click')
    const text = wrapper.text()
    expect(text).toContain('缠论指标工具箱')
    expect(text).toContain('主图叠加')
    expect(text).toContain('缠论结构')
    expect(text).toContain('高级别中枢叠加')
    expect(text).toContain('副图')
    expect(wrapper.find('.chan-toolbox-count').text()).toBe(String(activeCount(DEFAULT_CHAN_PREFERENCES)))
  })

  it('切换均线周期会 emit 新偏好', async () => {
    const wrapper = mountToolbox()
    await wrapper.find('.chan-toolbox-trigger').trigger('click')
    const buttons = wrapper.findAll('.chan-period')
    const ma5 = buttons.find(b => b.text() === 'MA5')
    await ma5!.trigger('click')
    const emitted = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as ChanIndicatorPreferences
    expect(emitted.maPeriods).toEqual([5, 20, 60])
  })

  it('关闭 MACD 副图会 emit', async () => {
    const wrapper = mountToolbox()
    await wrapper.find('.chan-toolbox-trigger').trigger('click')
    const rows = wrapper.findAll('.chan-indicator-row')
    const macdRow = rows.find(r => r.text().includes('MACD'))
    await macdRow!.trigger('click')
    const emitted = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as ChanIndicatorPreferences
    expect(emitted.subs).toEqual(['VOL'])
  })

  it('可开启 ATR 副图并保留原有副图选择', async () => {
    const wrapper = mountToolbox()
    await wrapper.find('.chan-toolbox-trigger').trigger('click')
    const rows = wrapper.findAll('.chan-indicator-row')
    const atrRow = rows.find(r => r.text().includes('ATR'))
    expect(atrRow!.text()).toContain('ATR(14)')
    await atrRow!.trigger('click')
    const emitted = wrapper.emitted('update:modelValue')?.at(-1)?.[0] as ChanIndicatorPreferences
    expect(emitted.subs).toEqual(['VOL', 'MACD', 'ATR'])
  })

  it('数据不足的均线周期标灰', async () => {
    const wrapper = mount(ChanToolbox, {
      props: { modelValue: { ...DEFAULT_CHAN_PREFERENCES }, barCount: 100, overlayOptions: [] },
      global: { plugins: [ElementPlus] },
    })
    await wrapper.find('.chan-toolbox-trigger').trigger('click')
    const ma250 = wrapper.findAll('.chan-period').find(b => b.text() === 'MA250')
    const ma60 = wrapper.findAll('.chan-period').find(b => b.text() === 'MA60')
    expect(ma250!.classes()).toContain('missing')
    expect(ma60!.classes()).not.toContain('missing')
  })
})
