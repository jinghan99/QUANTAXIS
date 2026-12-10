import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router'

const CockpitView = () => import('../views/cockpit/CockpitView.vue')
const MarketOverviewView = () => import('../views/market/MarketOverviewView.vue')
const BoardView = () => import('../views/market/BoardView.vue')
const BoardDetailView = () => import('../views/market/BoardDetailView.vue')
const MarketView = () => import('../views/market/MarketView.vue')
const AccountsView = () => import('../views/accounts/AccountsView.vue')
const CollectionView = () => import('../views/collection/CollectionView.vue')
const SystemView = () => import('../views/system/SystemView.vue')
const SignalSettingsView = () => import('../views/system/SignalSettingsView.vue')
const FunnelView = () => import('../views/strategies/funnel/FunnelView.vue')
const FunnelRunView = () => import('../views/strategies/funnel/FunnelRunView.vue')
const FunnelPositionsView = () => import('../views/strategies/funnel/FunnelPositionsView.vue')
const FunnelStockView = () => import('../views/strategies/funnel/FunnelStockView.vue')
const FunnelModelsView = () => import('../views/strategies/funnel/FunnelModelsView.vue')
const VpaView = () => import('../views/strategies/vpa/VpaView.vue')
const ChanView = () => import('../views/strategies/chan/ChanView.vue')
const ChanVpaView = () => import('../views/strategies/chanvpa/ChanVpaView.vue')
const DragonView = () => import('../views/strategies/dragon/DragonView.vue')
const AgentView = () => import('../views/agent/AgentView.vue')
const AgentSettingsView = () => import('../views/system/AgentSettingsView.vue')

const routes: RouteRecordRaw[] = [
  { path: '/', name: 'cockpit', component: CockpitView, meta: { title: '驾驶舱', caption: 'Cockpit' } },
  { path: '/market', name: 'market', component: MarketOverviewView, meta: { title: '行情中心', caption: 'Market' } },
  { path: '/market/boards', name: 'market-boards', component: BoardView, meta: { title: '板块行情', caption: 'Boards' } },
  { path: '/market/boards/:boardCode', name: 'market-board', component: BoardDetailView, meta: { title: '板块详情', caption: 'Board Detail' } },
  { path: '/market/kline', name: 'market-kline', component: MarketView, meta: { title: '行情 K 线', caption: 'Market Kline' } },
  { path: '/accounts', name: 'accounts', component: AccountsView, meta: { title: '账户分析', caption: 'Accounts' } },
  { path: '/collection', name: 'collection', component: CollectionView, meta: { title: '采集任务', caption: 'Collection' } },
  { path: '/system', name: 'system', component: SystemView, meta: { title: '系统状态', caption: 'System' } },
  { path: '/system/signals', name: 'signal-settings', component: SignalSettingsView, meta: { title: '信号管理', caption: 'Signals' } },
  { path: '/system/agent', name: 'agent-settings', component: AgentSettingsView, meta: { title: 'AI 模型', caption: 'AI Model' } },
  { path: '/agent', name: 'agent', component: AgentView, meta: { title: 'AI 研究助手', caption: 'Agent' } },
  { path: '/strategies/funnel', name: 'funnel', component: FunnelView, meta: { title: '漏斗选股', caption: 'Funnel' } },
  { path: '/strategies/funnel/positions', name: 'funnel-positions', component: FunnelPositionsView, meta: { title: '回测持仓', caption: 'Funnel Positions' } },
  { path: '/strategies/funnel/runs/:id', name: 'funnel-run', component: FunnelRunView, meta: { title: '漏斗扫描详情', caption: 'Funnel Run' } },
  { path: '/strategies/funnel/stocks/:security', name: 'funnel-stock', component: FunnelStockView, meta: { title: '个股行情', caption: 'Funnel Stock' } },
  { path: '/strategies/funnel/models', name: 'funnel-models', component: FunnelModelsView, meta: { title: '漏斗模型', caption: 'Funnel Models' } },
  { path: '/strategies/vpa', name: 'vpa', component: VpaView, meta: { title: 'VPA 量价研究', caption: 'VPA' } },
  { path: '/strategies/chan', name: 'chan', component: ChanView, meta: { title: '缠论结构', caption: 'Chan' } },
  { path: '/strategies/chanvpa', name: 'chanvpa', component: ChanVpaView, meta: { title: 'ChanVPA 策略', caption: 'ChanVPA' } },
  { path: '/strategies/dragon', name: 'dragon', component: DragonView, meta: { title: '龙头战法', caption: 'Dragon' } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

export const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})
