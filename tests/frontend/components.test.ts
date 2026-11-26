import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import StatCard from '../../frontend/src/shared/components/StatCard.vue'
import PanelCard from '../../frontend/src/shared/components/PanelCard.vue'
import StateBlock from '../../frontend/src/shared/components/StateBlock.vue'
import StatusTag from '../../frontend/src/shared/components/StatusTag.vue'
import HotSecuritiesCard from '../../frontend/src/components/strategies/vpa/HotSecuritiesCard.vue'
import DailyScanCard from '../../frontend/src/components/strategies/vpa/DailyScanCard.vue'

const global = { plugins: [ElementPlus] }

describe('stat card', () => {
  it('renders label, value and hint', () => {
    const wrapper = mount(StatCard, { props: { label: '日线记录', value: '816 万', hint: 'stock_day' }, global })
    expect(wrapper.text()).toContain('日线记录')
    expect(wrapper.text()).toContain('816 万')
    expect(wrapper.text()).toContain('stock_day')
    expect(wrapper.classes()).toContain('tone-default')
  })

  it('renders a skeleton while loading', () => {
    const wrapper = mount(StatCard, { props: { label: '账户', value: '—', loading: true }, global })
    expect(wrapper.find('.el-skeleton').exists()).toBe(true)
  })
})

describe('status tag', () => {
  it('maps known statuses and keeps unknown ones visible', () => {
    expect(mount(StatusTag, { props: { status: 'running' }, global }).text()).toContain('运行中')
    expect(mount(StatusTag, { props: { status: 'partial' }, global }).text()).toContain('部分完成')
    expect(mount(StatusTag, { props: { status: 'mystery' }, global }).text()).toContain('mystery')
  })

  it('animates only the running state', () => {
    const running = mount(StatusTag, { props: { status: 'running' }, global })
    expect(running.find('.dot.live').exists()).toBe(true)
    expect(running.classes()).toContain('is-running')

    const queued = mount(StatusTag, { props: { status: 'queued' }, global })
    expect(queued.find('.dot').exists()).toBe(false)
    expect(queued.classes()).not.toContain('is-running')
  })
})

describe('panel card states', () => {
  it('shows content when ready and empty state when empty', async () => {
    const ready = mount(PanelCard, { props: { title: '任务', empty: false }, slots: { default: '<p>rows</p>' }, global })
    expect(ready.text()).toContain('rows')

    const empty = mount(PanelCard, { props: { title: '任务', empty: true, emptyText: '没有任务' }, global })
    expect(empty.find('.el-empty').exists()).toBe(true)
    expect(empty.text()).toContain('没有任务')
  })

  it('shows an error with retry instead of pretending to be empty', async () => {
    const wrapper = mount(PanelCard, { props: { title: '任务', error: '服务不可用' }, global })
    expect(wrapper.find('.el-alert').exists()).toBe(true)
    expect(wrapper.text()).toContain('服务不可用')
    await wrapper.find('button').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })

  it('renders a loading skeleton', () => {
    const wrapper = mount(StateBlock, { props: { state: 'loading' }, global })
    expect(wrapper.find('.el-skeleton').exists()).toBe(true)
  })
})

describe('vpa hot securities card', () => {
  const items = [
    {
      security_id: 'SH:601899', name: '紫金矿业', position_operations: 3, last_position_at: '2026-11-07T09:00:00+00:00',
      views: 6, last_viewed_at: '2026-11-08T09:00:00+00:00', last_activity_at: '2026-11-08T09:00:00+00:00',
      models: ['backtest'], latest_date: '2026-11-06', latest_close: 28.28, score: 6.1,
    },
  ]

  it('shows activity reasons and emits the selected security', async () => {
    const wrapper = mount(HotSecuritiesCard, { props: { items, activeSecurity: 'SH:600000' }, global })
    expect(wrapper.text()).toContain('紫金矿业')
    expect(wrapper.text()).toContain('持仓 3 次')
    expect(wrapper.text()).toContain('查看 6 次')
    await wrapper.get('.hot-item').trigger('click')
    expect(wrapper.emitted('select')).toEqual([['SH:601899']])
  })

  it('keeps the empty state explicit', () => {
    const wrapper = mount(HotSecuritiesCard, { props: { items: [] }, global })
    expect(wrapper.text()).toContain('暂无持仓或查看记录')
  })
})

describe('vpa daily scan card', () => {
  const run = {
    run_id: 'r1', status: 'completed', as_of_date: '2026-11-06',
    total: 2, processed: 2, succeeded: 2, failed: 0, unavailable: 0,
    created_at: '2026-11-06T08:00:00+00:00', elapsed_seconds: 12.5,
  }
  const scans = [{
    security_id: 'SH:601899', name: '紫金矿业', as_of_date: '2026-11-06',
    status: 'completed', bias: 'bullish', evidence_strength: 'moderate',
    alerts: { critical: 0, warning: 2, info: 1 }, event_count: 8,
    last_close: 28.28, bar_date: '2026-11-06',
  }]

  it('shows the latest run and emits a security selection', async () => {
    const wrapper = mount(DailyScanCard, { props: { run, scans, activeSecurity: 'SH:600000' }, global })
    expect(wrapper.text()).toContain('成功 2')
    expect(wrapper.text()).toContain('紫金矿业')
    expect(wrapper.text()).toContain('偏多')
    await wrapper.get('.scan-item').trigger('click')
    expect(wrapper.emitted('select')).toEqual([['SH:601899']])
  })

  it('emits an explicit trigger and keeps an empty state', async () => {
    const wrapper = mount(DailyScanCard, { props: { run: null, scans: [] }, global })
    expect(wrapper.text()).toContain('尚无扫描结果；对应级别采集完成后自动运行')
    const button = wrapper.findAll('button').find(item => item.text().includes('立即扫描'))
    expect(button).toBeTruthy()
    await button!.trigger('click')
    expect(wrapper.emitted('trigger')).toHaveLength(1)
  })

  it('labels the 60-minute scan level explicitly', () => {
    const wrapper = mount(DailyScanCard, { props: { run: null, scans: [], timeframe: '60min' }, global })
    expect(wrapper.text()).toContain('全市场60分钟扫描')
    expect(wrapper.text()).toContain('60分钟量价事件')
  })

  it('emits the selected scan level from the real radio group', async () => {
    const wrapper = mount(DailyScanCard, { props: { run: null, scans: [] }, global })
    const hourly = wrapper.findAll('input[type="radio"]')
      .find(input => (input.element as HTMLInputElement).value === '60min')
    expect(hourly).toBeTruthy()
    await hourly!.setValue(true)
    expect(wrapper.emitted('timeframe-change')).toEqual([['60min']])
  })
})
