# 缠论结构页（`views/strategies/chan`）

| 项 | 值 |
|---|---|
| 路由 | `#/strategies/chan`（`app/router.ts`） |
| 后端 | `QUANTAXIS/QAWebServer/chanhandler.py`（`/chan/chart`、`/chan/table`、`/chan/insight`、`/chan/hot`、`/chan/watchlist`） |
| 入口 | `ChanView.vue` |
| 数据来源 | `stock_day`（日线，2020 起）/ `stock_min`（60m、15m 等，覆盖随采集增长，不预设起点）；`chan_watchlist`（自选） |
| 布局 | 详情条 → 单主图（级别可切，含 MA/成交量/MACD）+ 右侧热门（VPA 口径）→ 今日提醒/事件/单股资金回测/后续概率 → 指标表（倒序） |

## 组件与职责

| 文件 | 职责 |
|---|---|
| `ChanView.vue` | 标的/区间/级别选择、并联请求、加自选、信号榜与抽屉接线 |
| `.../components/strategies/chan/ChanChart.vue` | 主图渲染：K 线、笔、线段、中枢（canvas 叠加层）、买卖点；支持高一级中枢虚线叠加 |
| `.../components/strategies/chan/chanZones.ts` | 跨级别日期吸附（纯函数）、叠加层配色、级别阶梯 |
| `.../components/strategies/chan/chanTimeAxis.ts` | 时间轴中文刻度与十字光标格式（按级别粒度） |
| `.../components/strategies/chan/chanIndicators.ts` | MA / MACD / 成交量 / ATR 计算 |
| `.../components/strategies/chan/SecurityDetailBar.vue` | 主图上方一行：价格、结构摘要、持仓、刷新行情 |
| `.../components/strategies/chan/ChanToolbox.vue` | 指标工具箱：主图叠加/缠论结构/高级别叠加/副图 |
| `.../components/strategies/chan/chanIndicatorCatalog.ts` | 工具箱偏好（版本化、校验、预设） |
| `.../components/strategies/chan/HotSecuritiesCard.vue` | 信号榜（前 6，含「更多」） |
| `.../components/strategies/chan/SecurityDrawer.vue` | 抽屉：热门 / 自选 / 持仓 |
| `.../components/strategies/chan/ChanInsightPanels.vue` | 固定四区块：今日事件提醒、事件明细、单股资金回测、后续涨跌概率（1/3/5/10/20 日） |
| `api/strategies/chan/index.ts` | 类型与请求封装（统一走 `shared/api/client`） |

## 数据与口径

- **只读**接口与**用户点击写入**接口分开：`/chan/watchlist` 仅在点「加/移自选」时单文档 upsert/delete。
- 主图级别：60 分钟 / 日线 / 周线 / 月线；周/月由后端从日线**向上聚合**，不向下拆分。
- 叠加层只允许**更高级别**：60m→{D,W,M}，D→{W,M}，W→{M}，M→∅（`HIGHER_LEVEL`）。
- 高一级中枢的起止日期会**吸附到主图 bar**：起点取当日第一根、终点取当日最后一根。
  分钟级主图必须返回带时分秒的 bar 时间，否则 `timeToCoordinate` 找不到时间点、中枢整体消失。
- 分型默认关闭（每根 K 线一个箭头，噪声最大）；线段默认关闭；分型/线段可在「图层」里打开。

## 策略洞察（`/chan/insight`）

- **仅日线**：加载 `2020-01-01` 起的历史（可用 `history_start` 覆盖）；`start/end` 只限制事件展示与资金回测窗口，概率使用更长历史以获得样本。
- **复权口径**：`/chan/chart` 支持 `adjust=raw|qfq`（`qfq` 读 `stock_day_qfq` 规范快照，未覆盖时返回 `coverage=partial`）；**`/chan/insight` 固定不复权**，传 `adjust=qfq` 会显式 400，回测/概率不与前复权口径混用。
- **今日事件提醒**：以最新已完成日线为数据日，展示当天新确认买卖点、最近 5 根 K 线内待确认信号、回测持仓的移动止损/跌破失效价风险；无提醒时显示“数据日 … 无新事件提醒”并列出最近事件，不伪造提醒。数据日不是今天时明确标注。
- **事件明细**：B1/B2/B3/S1/S2/S3 的观察日、确认日、方向、状态、触发价、失效价、强度与中枢/力度证据；按确认日倒序。
- **单股资金回测**：复用 `QAStrategy/chan/backtest.py`，默认 10 万、`trailing 8%`、收盘信号→次日开盘、T+1、整手、涨跌停、佣金/印花税/过户费/滑点；展示指标、资金曲线、逐笔回合（含未平仓）与逐笔对账结果。
- **后续涨跌概率**：1（明日）/3/5/10/20 个交易日；只统计确认日之后已走完 horizon 的历史信号，按“同类型信号 → 同方向信号 → 全样本基准”固定降级，展示样本量、基准概率、Wilson 95% 区间与相对基准差值。该口径是**样本内描述性频率，未做样本外验证**，不构成收益承诺。
- 60 分钟/周线/月线暂不提供该洞察；切换级别时面板显示明确原因，不发请求或伪造日线结果。
- 接口失败显示 `ApiError` 原因；历史不足 120 根返回 422 `unavailable`；数据库不可用/超时为 503。

## 错误与空态

- 主图请求失败：`PanelCard` 显示错误 + 失败原因，不渲染空图。
- 叠加级别失败：`ElMessage.warning` 明确列出「周线中枢不可用：…」，主图仍正常。
- 信号榜 `warming`（后端冷启动扫描未完成）：页面自动重试 2 次；仍失败则显示警告，不显示空表。
- 持仓为空：显示「账户当前无持仓」，与加载中、失败区分。

## 指标工具箱

- 分组：主图叠加（均线预设 + 单周期）/ 缠论结构 / 高级别中枢叠加 / 副图（VOL、MACD、ATR）；
- 副图 ATR(14) 采用 Wilder 平滑，单位为价格；不足 15 根时不绘制（不补 0）；
- 偏好存 `localStorage['qa.chan.indicators.v2']`，损坏或版本不符回退默认；
- 主图固定 420px，每个副图 110px；关副图只缩总高，不压缩主图；
- 均线周期超过当前 bar 数时标灰且不绘制。

## 交互约定

- 证券输入为远程搜索（`/desk/securities`），可直接输入代码或名称；
- 热门股票与 VPA 共用 `/vpa/api/hot`（近 90 天持仓与查看记录，服务端上限 30 条）；
  缠论信号榜保留在「更多」抽屉的独立页签；
- 指标表固定 `order=desc`（最新 bar 在最上），时间列按级别只显示日期/时分；
- 最近打开的标的写入 `localStorage['chan.lastSecurity']`，下次进入自动加载。

## 刷新行情

- 按钮在详情条右侧，二次确认后调用 `POST /data/collection/tasks`（单标的、单级别、增量、**最近 180 天**）；
- 截止日包含**当天已完成的 bar**：60 分钟取今天，日/周/月 15:00 后取今天、否则上一交易日；
- 月线由日线聚合，因此月线级别刷新的是 `day`；
- 已有同周期任务运行时后端返回 409，页面提示「已有同周期采集任务在运行」，不重试、不伪装成功；
- 任务一直 `queued`（排在其它采集之后）时，10 秒后提示"完成后刷新页面"。

## 已知限制

- 60 分钟图不再按固定起点裁剪：起止日直接用用户选择，能显示多少由 `stock_min` 已采集范围决定；后端只返回 `datetime <= now` 的已完成 bar（`end` 当天已走完的 bar 会显示）。
- `stock_day` 为原始价（`adj_mode=raw`），非前复权；K 线详情叠加默认使用与主图一致的 `adjust=qfq`（规范快照 2020 起），`insight` 仍固定 raw。
- 中枢框画在 canvas 叠加层，`z-index` 必须高于 lightweight-charts 内部 canvas（1/2），否则整层不可见。共享绘制已抽到 `shared/components/chanOverlay.ts`，`ChanChart` 与 `KlineChart` 共用。
- 信号榜股票池取当前 `stock_list`，含幸存者偏差（见 `doc/chan/ACCEPTANCE.md`）。
- 策略洞察仅日线；概率为样本内历史条件频率（未做样本外验证），不是收益预测；单股资金回测不是组合回测。

## 验证

```bash
npm --prefix frontend run build
npm --prefix frontend test        # 含 tests/frontend/chan-chart-overlay.test.ts、chan-insight.test.ts
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
    tests.QAStrategy.chan.test_insight tests.QAWebServer.chan.test_payload -v
```

浏览器验收：`#/strategies/chan` → 确认主图、今日事件提醒、事件、单股资金回测、1/3/5/10/20 日概率；
核对 `/chan/insight` 200、console 无 error，并留存截图。2026-11-13 实测 SH601899：
今日提醒为移动止损（收盘 26.78 < 阈值 27.122），明日上涨概率 66.67%（样本 15，同方向信号），
截图 `.playwright-mcp/shot-chan-insight-alerts-final.png`、`shot-chan-insight-probability-final.png`；
接口原文 `doc/chan/cases/chan_insight_20261113_SH601899.json`、`chan_insight_20261113_SH600000.json`。

指标工具箱 ATR(14) 复验（2026-11-23）：`#/strategies/chan?security=SH:600000` 开启 ATR 后图表 640 → 750px、角标 8 → 9，`localStorage['qa.chan.indicators.v2']` 记录 `subs: ["VOL","MACD","ATR"]`，刷新后仍开启，console 0 error；截图 `samples/indicator-toolbox/atr-chan-2026-11-23.png`。
