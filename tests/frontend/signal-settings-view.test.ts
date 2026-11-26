import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus, { ElMessageBox } from 'element-plus'
import SignalSettingsView from '../../frontend/src/views/system/SignalSettingsView.vue'
import { getSignalFeed, getSignalSettings, refreshSignals, saveSignalSettings } from '../../frontend/src/api/signals'

vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))

const settings = {
  channels: {
    chan: {
      enabled: true,
      types: { B1: true, S1: true },
      params: { basis: 'bi', lookback_bars: 10, pending_bars: 5 },
    },
    vpa: { enabled: true, types: { vpa_event: true }, params: { timeframe: 'day' } },
    risk: {
      enabled: true,
      types: { stop_loss: true, take_profit: true },
      params: { stop_loss_pct: 8, take_profit_pct: 15 },
    },
    funnel: { enabled: false, types: { funnel_buy: true }, params: { max_candidates: 200 } },
  },
  scopes: { position: true, watchlist: true, other: false },
  severity_min: 'info',
  environment: 'dev',
  updated_at: '2026-11-14T12:00:00+00:00',
  updated_by: 'user',
}

const settingsPayload = {
  status: 'available',
  environment: 'dev',
  settings,
  options: {
    channels: {
      chan: {
        label: '缠论信号', description: '日线买卖点',
        types: [{ value: 'B1', label: '一买' }, { value: 'S1', label: '一卖' }],
        params: { basis: { label: '中枢基准', type: 'choice', choices: ['bi', 'xd'], default: 'bi' } },
      },
      vpa: {
        label: 'VPA 量价信号', description: '全市场量价扫描',
        types: [{ value: 'vpa_event', label: '数据日量价事件' }],
        params: { timeframe: { label: '周期', type: 'choice', choices: ['day'], default: 'day' } },
      },
      risk: {
        label: '止损止盈', description: '持仓计划价或阈值',
        types: [{ value: 'stop_loss', label: '止损提醒' }, { value: 'take_profit', label: '止盈提醒' }],
        params: {
          stop_loss_pct: { label: '止损阈值（%）', type: 'float', min: 0.1, max: 50, default: 8 },
          take_profit_pct: { label: '止盈阈值（%）', type: 'float', min: 0.1, max: 200, default: 15 },
        },
      },
      funnel: {
        label: '漏斗信号', description: '最近一次漏斗扫描',
        types: [{ value: 'funnel_buy', label: '漏斗买入候选' }],
        params: { max_candidates: { label: '候选上限', type: 'int', min: 1, max: 1000, default: 200 } },
      },
    },
    scopes: [
      { value: 'position', label: '持仓' },
      { value: 'watchlist', label: '自选' },
      { value: 'other', label: '其他（全市场扫描）' },
    ],
    severities: [
      { value: 'info', label: '提示' },
      { value: 'warning', label: '警示' },
      { value: 'critical', label: '重要' },
    ],
  },
  scope_counts: {
    position: 3,
    watchlist: 4,
    other: {
      vpa_as_of: '2026-11-09', vpa_directional: 94,
      funnel_as_of: '2026-11-10', funnel_candidates: 55,
      note: '「其他」只覆盖已保存的全市场扫描信号，不在请求时重算全市场',
    },
    notes: [],
  },
}

const delivery = {
  delivery_id: 'dev-manual-abc123',
  environment: 'dev',
  trigger: 'manual',
  status: 'partial',
  as_of: '2026-11-13',
  scopes: ['position', 'watchlist'],
  counts: { collected: 8, delivered: 8, filtered: 0, inserted: 8, updated: 0 },
  sources: [
    { source: 'chan', label: '缠论', status: 'available', as_of: '2026-11-13',
      scanned: 7, messages: 5, notes: [] },
    { source: 'vpa', label: 'VPA', status: 'degraded', as_of: '2026-11-09',
      scanned: 7, messages: 3, notes: ['VPA 最新数据日 2026-11-09 落后于最后交易日 2026-11-13'] },
  ],
  notes: [],
  started_at: '2026-11-14T12:00:00+00:00',
  finished_at: '2026-11-14T12:00:01+00:00',
  duration_ms: 900,
  dry_run: false,
}

const feed = {
  status: 'available', environment: 'dev', items: [], total: 0, unread: 0, total_all: 0,
  limit: 10, offset: 0, channel: 'all', scope: 'all', severity_min: 'info', unread_only: false,
  summary: { total: 0, unread: 0, by_channel: {}, by_scope: {} },
  latest_delivery: delivery,
}

vi.mock('../../frontend/src/api/signals', () => ({
  getSignalSettings: vi.fn(async () => settingsPayload),
  getSignalFeed: vi.fn(async () => feed),
  saveSignalSettings: vi.fn(async (payload: unknown) => ({ status: 'saved', settings: payload })),
  refreshSignals: vi.fn(async () => delivery),
  markSignalsRead: vi.fn(async () => ({ status: 'available', updated: 1 })),
}))

async function mountView() {
  const wrapper = mount(SignalSettingsView, {
    global: { plugins: [ElementPlus], stubs: { SecurityTag: true } },
  })
  await flushPromises()
  return wrapper
}

function findButton(wrapper: Awaited<ReturnType<typeof mountView>>, text: string) {
  return wrapper.findAll('button').find(button => button.text().includes(text))
}

beforeEach(() => {
  vi.mocked(getSignalSettings).mockResolvedValue(settingsPayload)
  vi.mocked(getSignalFeed).mockResolvedValue(feed)
  vi.mocked(refreshSignals).mockResolvedValue(delivery)
})

describe('SignalSettingsView', () => {
  it('renders channel toggles, scope counts and the latest delivery receipt', async () => {
    const wrapper = await mountView()
    const text = wrapper.text()

    expect(getSignalSettings).toHaveBeenCalled()
    expect(text).toContain('信号管理')
    expect(text).toContain('缠论信号')
    expect(text).toContain('止损止盈')
    expect(text).toContain('持仓证券')
    expect(text).toContain('VPA 数据日 / 方向性')
    expect(text).toContain('2026-11-09 · 94 条')
    expect(text).toContain('最近投递回执')
    expect(text).toContain('dev-manual-abc123')
    expect(text).toContain('降级')
    expect(text).toContain('VPA 最新数据日 2026-11-09 落后于最后交易日 2026-11-13')
  })

  it('keeps save disabled until a switch changes, then posts the channel state', async () => {
    const wrapper = await mountView()
    const saveButton = findButton(wrapper, '保存设置')
    expect(saveButton?.attributes('disabled')).toBeDefined()

    const switches = wrapper.findAllComponents({ name: 'ElSwitch' })
    expect(switches.length).toBe(4)
    switches[2].vm.$emit('update:modelValue', false)
    await flushPromises()

    const enabledSave = findButton(wrapper, '保存设置')
    expect(enabledSave?.attributes('disabled')).toBeUndefined()
    await enabledSave!.trigger('click')
    await flushPromises()

    expect(saveSignalSettings).toHaveBeenCalledTimes(1)
    const payload = vi.mocked(saveSignalSettings).mock.calls[0][0] as Record<string, any>
    expect(payload.channels.risk.enabled).toBe(false)
    expect(payload.scopes).toEqual({ position: true, watchlist: true, other: false })
  })

  it('runs a manual delivery after confirmation and shows the receipt', async () => {
    const confirmSpy = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm')
    const wrapper = await mountView()
    const button = findButton(wrapper, '立即检查信号')
    expect(button).toBeTruthy()
    await button!.trigger('click')
    await flushPromises()

    expect(confirmSpy).toHaveBeenCalled()
    expect(refreshSignals).toHaveBeenCalledWith({ trigger: 'manual' })
    expect(wrapper.text()).toContain('投递 8')
    confirmSpy.mockRestore()
  })

  it('surfaces a settings load failure instead of showing defaults', async () => {
    vi.mocked(getSignalSettings).mockRejectedValueOnce(new Error('信号接口超时'))
    const wrapper = await mountView()
    expect(wrapper.text()).toContain('信号设置加载失败')
    expect(wrapper.text()).toContain('信号接口超时')
  })
})
