# ChanVPA 策略页

- 路由：`/strategies/chanvpa`（导航“研究工作台 → ChanVPA 策略”）
- 接口：`GET /chanvpa/api/defaults`、`POST /chanvpa/api/analyze`（只读）
- 组件：`ChanVpaInsightPanels.vue`（四区块）、共享 `PanelCard/StatCard/StatusTag/StateBlock/SecurityTag/SecuritySearch/LineChart`
- 数据：缠论结构 + VPA 量价特征，价格基准 canonical QFQ，量单位股

页面能力：

1. 证券搜索与 **分析窗口自然日**（默认 730，可调 250–3650，随值给出调整建议）；
2. **结构与量价叠加（主图）**：位于标题下方第一张卡片；共享 `KlineChart` 画 K 线 +
   笔/中枢/买卖点 + VPA 事件标记；默认开启笔/中枢/买卖点，标记可开关；
3. **三评分体系**：Chan / VPA（Supply + Demand）/ Trend，展示子项、门控、阶段、加减分与可信度；
   综合分为 `null` 时显示“不可评估”，不补分；
4. **沪市 B2 上涨概率榜**：沪市 A 股（排除 ST/退）最近窗口的 B2，按历史上涨概率
   （个股收缩 → 池基准）排序；显示样本/口径/edge/评分；点击行回填证券并重算；
   `warming` 显示预筛/分析进度；
5. B2 信号表（确认日、评分、等级、可执行、回撤、量比、RR、止损、门槛原因）；
6. 四区块：今日事件提醒 / 事件明细 / 单股资金回测 / 1-3-5-10-20 日概率；
6. **记忆上次证券与窗口**（`chanvpa.lastSecurity` / `chanvpa.windowDays`），再次进入自动恢复并重算；
7. **概率降级**：条件样本不足时展示全样本基准率，并标注“基准率降级”与基准样本量；
8. **当前建议概率**：买入（上涨）/卖出（下跌）/持平，标注历史频率、不构成指令；
9. **回测口径**：优先可执行 B2；没有时回退“结构口径（含未过门槛 B2）”，显式标注仅研究；
10. **无 B2 空态**：B2 卡片展示结构摘要（趋势/中枢/笔/位置/信号计数）；
   事件明细回退量价事件；回测回退同期买入持有基准；概率显示基准率并标注无信号样本；
11. 明确区分 `completed/partial/unavailable/insufficient_samples`，缺失显示原因，不显示假百分比。

验证：

```bash
npm --prefix frontend test
npm --prefix frontend run build
```

浏览器验收：打开 `#/strategies/chanvpa`，切换证券/窗口，核对四区块、网络响应与 console。
