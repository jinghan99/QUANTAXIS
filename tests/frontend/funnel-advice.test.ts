import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ElementPlus from 'element-plus'
import FunnelAdvicePanel from '../../frontend/src/components/strategies/funnel/FunnelAdvicePanel.vue'

const { getAdvice } = vi.hoisted(() => ({ getAdvice: vi.fn() }))

vi.mock('../../frontend/src/api/agent', () => ({ getFunnelAdvice: getAdvice }))

const card = {
  advice_version: 'funnel-advice-v1',
  security_id: 'SZ:301190',
  name: '善水科技',
  run_id: '86bacaf7206f4b41b081efd5325fd7d8',
  as_of_date: '2026-12-03',
  target_date: '2026-12-04',
  run_status: 'partial',
  signal: 'buy',
  tier: 'buy',
  tier_label: '建议入手（研究）',
  tier_reasons: ['漏斗信号为买入（buy）', '风险收益比 2.24 ≥ 2'],
  scores: { total: 78.75, probability: 65.96 },
  close: 35.4,
  plan: {
    basis: 'qfq', entry_price: 34.87, entry_low: 34.7, entry_high: 35.04,
    stop_loss: 28.28, target_price: 49.64, rr_ratio: 2.24,
    position_pct: 5.3, risk_budget_pct: 1,
    executable_entry: 35, executable_stop: 28.4, executable_target: 49.8,
  },
  technical: { atr: 2.85, ma20: 28.86, price_vs_ma20: 12 },
  evidence: ['满足买入条件', '板块净流入'],
  risks: ['最近扫描状态为 partial，候选可能不完整', '新闻与公告数据尚未接入'],
  data_quality: { news: 'unavailable', intraday: 'not_used', note: '仅本地数据' },
  disclaimer: '研究结论，不构成投资建议；不创建账户、不下单、不承诺收益。',
  replay: {
    status: 'available', samples: 2, win_rate_pct: 50, avg_return_pct: 11.95,
    best_pct: 42.64, worst_pct: -18.74, horizon_days: 10, min_samples: 5,
    entry_rule: '扫描日次一交易日开盘价',
    exit_rule: '触及失效价/目标价，或持有 N 日收盘退出',
    note: '研究近似：前复权、不计费用/滑点/T+1/涨跌停；不构成收益承诺。',
    trades: [
      { as_of: '2026-01-02', entry_date: '2026-01-05', entry: 34.8,
        exit_date: '2026-01-06', exit: 49.64, return_pct: 42.64, result: 'target' },
      { as_of: '2026-01-06', entry_date: '2026-01-07', entry: 34.8,
        exit_date: '2026-01-07', exit: 28.28, return_pct: -18.74, result: 'stop' },
    ],
  },
}

async function mountPanel() {
  const wrapper = mount(FunnelAdvicePanel, {
    props: { securityId: 'SZ:301190', runId: '86bacaf7206f4b41b081efd5325fd7d8' },
    global: { plugins: [ElementPlus] },
  })
  await flushPromises()
  return wrapper
}

describe('FunnelAdvicePanel', () => {
  it('renders deterministic levels, narrative, risks and replay', async () => {
    getAdvice.mockResolvedValue({
      status: 'available', card, narrative: '该股满足漏斗买入条件，但扫描为 partial，且新闻未接入。',
      narrative_status: 'generated', narrative_error: null, narrative_run_id: 'agent_1',
    })
    const wrapper = await mountPanel()
    const text = wrapper.text()
    expect(text).toContain('建议入手（研究）')
    expect(text).toContain('34.70 – 35.04')
    expect(text).toContain('28.28')
    expect(text).toContain('49.64')
    expect(text).toContain('2.24 : 1')
    expect(text).toContain('5.3%')
    expect(text).toContain('该股满足漏斗买入条件')
    expect(text).toContain('新闻与公告数据尚未接入')
    expect(text).toContain('历史回放')
    expect(text).toContain('样本 2')
    expect(text).toContain('研究结论，不构成投资建议')
  })

  it('keeps the deterministic card when the model is unavailable', async () => {
    getAdvice.mockResolvedValue({
      status: 'available', card, narrative: null, narrative_status: 'unavailable',
      narrative_error: '尚未配置模型提供方', narrative_run_id: null,
    })
    const wrapper = await mountPanel()
    const text = wrapper.text()
    expect(text).toContain('AI 解读暂不可用')
    expect(text).toContain('尚未配置模型提供方')
    expect(text).toContain('建议入手（研究）')
  })

  it('shows an explicit error state when the backend fails', async () => {
    getAdvice.mockRejectedValue(new Error('没有该证券的漏斗扫描记录'))
    const wrapper = await mountPanel()
    expect(wrapper.text()).toContain('没有该证券的漏斗扫描记录')
  })
})
