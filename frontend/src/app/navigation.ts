/** Portal runtime configuration + navigation model (shared by shell and tests). */

export type StrategyId = 'funnel' | 'vpa' | 'chanvpa' | 'dragon'

export interface PortalConfiguration {
  environment: 'dev' | 'prod'
  label: string
  strategies: Record<StrategyId, { enabled: boolean; reason: string }>
}

export function parseConfiguration(value: unknown): PortalConfiguration {
  const config = value as PortalConfiguration
  if (!config || !['dev', 'prod'].includes(config.environment) || typeof config.label !== 'string'
    || !config.label.trim()) throw new Error('门户环境配置缺失或不合法')
  for (const id of ['funnel', 'vpa', 'chanvpa', 'dragon'] as const) {
    if (typeof config.strategies?.[id]?.enabled !== 'boolean' || typeof config.strategies[id].reason !== 'string') {
      throw new Error('策略入口配置缺失')
    }
  }
  return config
}

export const fallbackConfiguration: PortalConfiguration = {
  environment: 'dev',
  label: '开发环境',
  strategies: {
    funnel: { enabled: false, reason: '环境配置尚未加载' },
    vpa: { enabled: false, reason: '环境配置尚未加载' },
    chanvpa: { enabled: false, reason: '环境配置尚未加载' },
    dragon: { enabled: false, reason: '环境配置尚未加载' },
  },
}

export interface Workspace {
  id: StrategyId
  title: string
  subtitle: string
  description: string
  url: string
  enabled: boolean
  reason: string
}

export const workspaces: readonly Omit<Workspace, 'enabled' | 'reason'>[] = Object.freeze([
  {
    id: 'funnel',
    title: '漏斗选股',
    subtitle: 'FUNNEL RESEARCH',
    description: '核对输入与参数，查看研究扫描、候选及逐层筛选证据。',
    url: '/strategies/funnel',
  },
  {
    id: 'vpa',
    title: 'VPA 量价研究',
    subtitle: 'VOLUME PRICE ANALYSIS',
    description: '在量价图表、结构事件和逐日回放中核对研究假设。',
    url: '/strategies/vpa',
  },
  {
    id: 'chanvpa',
    title: 'ChanVPA 策略',
    subtitle: 'CHAN STRUCTURE + VPA',
    description: '用缠论定位买点、VPA 验证供需，核对 B2 评分与四区块洞察。',
    url: '/strategies/chanvpa',
  },
  {
    id: 'dragon',
    title: '龙头战法',
    subtitle: 'DRAGON LEADER',
    description: '行情开关、最题材、龙头候选、顶部风险与第二春，只读研究。',
    url: '/strategies/dragon',
  },
])

export function configuredWorkspaces(config: PortalConfiguration): Workspace[] {
  return workspaces.map(item => ({
    ...item,
    enabled: config.strategies[item.id]?.enabled ?? false,
    reason: config.strategies[item.id]?.reason ?? '',
  }))
}

export type IconId =
  | 'gauge' | 'chart' | 'wallet' | 'tasks' | 'settings' | 'bell'
  | 'flask' | 'menu' | 'close' | 'refresh' | 'external' | 'search' | 'chevron'

export interface NavItem {
  id: string
  title: string
  caption: string
  path: string
  icon: IconId
}

export const primaryNav: readonly NavItem[] = Object.freeze([
  { id: 'cockpit', title: '驾驶舱', caption: 'Cockpit', path: '/', icon: 'gauge' },
  { id: 'market', title: '行情中心', caption: 'Market', path: '/market', icon: 'chart' },
  { id: 'boards', title: '板块行情', caption: 'Boards', path: '/market/boards', icon: 'chart' },
  { id: 'accounts', title: '账户分析', caption: 'Accounts', path: '/accounts', icon: 'wallet' },
  { id: 'collection', title: '采集任务', caption: 'Collection', path: '/collection', icon: 'tasks' },
  { id: 'signals', title: '信号管理', caption: 'Signals', path: '/system/signals', icon: 'bell' },
  { id: 'agent-settings', title: 'AI 模型', caption: 'AI Model', path: '/system/agent', icon: 'settings' },
  { id: 'system', title: '系统状态', caption: 'System', path: '/system', icon: 'settings' },
])

export const researchNav: readonly NavItem[] = Object.freeze([
  { id: 'funnel', title: '漏斗选股', caption: 'Funnel', path: '/strategies/funnel', icon: 'flask' },
  { id: 'funnel-positions', title: '回测持仓', caption: 'Funnel Positions', path: '/strategies/funnel/positions', icon: 'wallet' },
  { id: 'vpa', title: 'VPA 研究', caption: 'VPA', path: '/strategies/vpa', icon: 'flask' },
  { id: 'chan', title: '缠论结构', caption: 'Chan', path: '/strategies/chan', icon: 'flask' },
  { id: 'chanvpa', title: 'ChanVPA 策略', caption: 'ChanVPA', path: '/strategies/chanvpa', icon: 'flask' },
  { id: 'dragon', title: '龙头战法', caption: 'Dragon', path: '/strategies/dragon', icon: 'flask' },
  { id: 'agent', title: 'AI 研究助手', caption: 'Agent', path: '/agent', icon: 'flask' },
])
