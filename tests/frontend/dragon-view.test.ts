import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import DragonView from '../../frontend/src/views/strategies/dragon/DragonView.vue'

const api = vi.hoisted(() => ({
  getDefaults: vi.fn(),
  submitScan: vi.fn(),
  getRun: vi.fn(),
  getCandidates: vi.fn(),
  getInsight: vi.fn(),
  listRuns: vi.fn(),
  getHistory: vi.fn(),
}))
vi.mock('../../frontend/src/api/strategies/dragon', () => api)

const run = {
  run_id: 'r1', status: 'completed', phase: 'finished', as_of: '2026-01-30',
  candidate_count: 1, event_count: 1, filtered_count: 0,
  regime_label: '进攻', regime_state: 'offense',
  board_basis: 'funnel_board_memberships', board_pit: true,
  diagnostics: [], pit_warnings: [],
}

const candidate = {
  security_id: 'SH:600000', name: '甲', board_name: '板块一',
  score: 0.9, rank: 1, stage: 'leader',
  metrics: { ret: 0.1, consec_limit: 1, amount: 100000000, close: 11 },
  top_risk: { risk_score: 0.1, status: 'available' },
  second_wave: { state: 'none', status: 'available' },
}

beforeEach(() => {
  vi.clearAllMocks()
  api.getDefaults.mockResolvedValue({
    status: 'available', strategy_id: 'dragon', as_of: '2026-01-30',
    parameters: {}, parameters_hash: 'abc', coverage: {},
    unavailable: [], methodology: [],
  })
  api.submitScan.mockResolvedValue({ status: 'queued', run_id: 'r1', run: { ...run, status: 'queued' } })
  api.getRun.mockResolvedValue({ status: 'completed', run })
  api.getCandidates.mockResolvedValue({
    status: 'completed', run, items: [candidate], events: [], filtered: [],
  })
  api.getInsight.mockResolvedValue({ signal_basis: 'dragon_events' })
  api.listRuns.mockResolvedValue({ status: 'available', items: [] })
  api.getHistory.mockResolvedValue({ status: 'available', items: [] })
})

describe('DragonView', () => {
  it('loads defaults, runs a scan and renders candidates', async () => {
    vi.useFakeTimers()
    try {
      const wrapper = mount(DragonView, {
        global: {
          plugins: [ElementPlus],
          stubs: { SecurityTag: true, DragonInsightPanels: true },
        },
      })
      await flushPromises()
      expect(wrapper.text()).toContain('龙头战法')
      expect(wrapper.text()).toContain('2026-01-30')

      const scan = wrapper.findAll('button').find(button => button.text().includes('开始扫描'))
      expect(scan).toBeTruthy()
      await scan!.trigger('click')
      await flushPromises()
      expect(api.submitScan).toHaveBeenCalled()

      await vi.advanceTimersByTimeAsync(1500)
      await flushPromises()
      expect(api.getRun).toHaveBeenCalledWith('r1')
      expect(api.getCandidates).toHaveBeenCalledWith('r1')
      expect(wrapper.text()).toContain('SH:600000')
      expect(wrapper.text()).toContain('龙头')
    } finally {
      vi.useRealTimers()
    }
  })

  it('auto-loads the latest completed run on mount', async () => {
    api.listRuns.mockResolvedValue({ status: 'available', items: [run] })
    const wrapper = mount(DragonView, {
      global: {
        plugins: [ElementPlus],
        stubs: { SecurityTag: true, DragonInsightPanels: true },
      },
    })
    await flushPromises()
    expect(api.listRuns).toHaveBeenCalled()
    expect(api.getCandidates).toHaveBeenCalledWith('r1')
    expect(wrapper.text()).toContain('SH:600000')
    expect(wrapper.text()).not.toContain('未运行')
  })

  it('polls when the latest run is still queued', async () => {
    vi.useFakeTimers()
    try {
      api.listRuns.mockResolvedValue({
        status: 'available', items: [{ ...run, status: 'queued' }],
      })
      mount(DragonView, {
        global: {
          plugins: [ElementPlus],
          stubs: { SecurityTag: true, DragonInsightPanels: true },
        },
      })
      await flushPromises()
      await vi.advanceTimersByTimeAsync(1600)
      await flushPromises()
      expect(api.getRun).toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('renders daily history and opens the drawer for a day', async () => {
    api.listRuns.mockResolvedValue({ status: 'available', items: [run] })
    api.getHistory.mockResolvedValue({
      status: 'available',
      items: [{
        as_of: '2026-01-30', run_id: 'r1', status: 'completed',
        candidate_count: 1, event_count: 0, filtered_count: 0,
        board_basis: 'funnel_board_memberships', board_pit: true,
        created_at: '2026-01-30T10:00:00+08:00',
        top: [candidate],
      }],
    })
    const wrapper = mount(DragonView, {
      global: {
        plugins: [ElementPlus],
        stubs: { SecurityTag: true, DragonInsightPanels: true },
      },
    })
    await flushPromises()
    expect(api.getHistory).toHaveBeenCalled()
    expect(wrapper.text()).toContain('历史推荐')
    // 状态与口径必须中文展示，不能出现英文枚举或被截断的原文
    expect(wrapper.text()).toContain('已完成')
    expect(wrapper.text()).not.toContain('complet')
    expect(wrapper.text()).toContain('板块成员 PIT')
    expect(wrapper.text()).not.toContain('funnel_board_memberships')
    expect(wrapper.text()).not.toContain('finished')
    expect(wrapper.text()).toContain('1 个交易日')
    expect(wrapper.text()).toContain('已完成')
  })

  it('clicking a history row loads that run candidates into the drawer', async () => {
    api.listRuns.mockResolvedValue({
      status: 'available', items: [{ ...run, run_id: 'r0' }],
    })
    api.getHistory.mockResolvedValue({
      status: 'available',
      items: [{
        as_of: '2026-01-29', run_id: 'r1', status: 'completed',
        candidate_count: 1, event_count: 0, filtered_count: 0,
        board_basis: 'funnel_board_memberships', board_pit: true,
        created_at: '2026-01-29T10:00:00+08:00',
        top: [{ ...candidate, security_id: 'SH:600519', name: '乙' }],
      }],
    })
    const wrapper = mount(DragonView, {
      global: {
        plugins: [ElementPlus],
        stubs: { SecurityTag: true, DragonInsightPanels: true },
      },
    })
    await flushPromises()
    const row = wrapper.findAll('tr').find(node => node.text().includes('2026-01-29'))
    expect(row).toBeTruthy()
    await row!.trigger('click')
    await flushPromises()
    expect(api.getCandidates).toHaveBeenCalledWith('r1')
    expect(wrapper.text()).toContain('推荐')
    expect(api.getCandidates).toHaveBeenCalledWith('r1')
  })
})
