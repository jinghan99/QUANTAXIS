# 行情中心

## 职责

- `/market`：A 股市场概览（涨跌分布、涨跌停、昨日涨停收益、大盘评级、指数卡、个股行情表）。
- `/market/kline`：单只证券 K 线详情，上方为 K 线，下方依次为漏斗时间轴、VPA 事件日志、缠论信号、持仓操作与逐日明细；保留持仓买卖标记与账户类型切换。
- K 线使用共享「指标工具箱」：主图均线预设（默认 MA5/10/20/60）与 BOLL 二选一，副图 VOL/MACD/RSI/KDJ；按 `market` 键记住选择，详见 `shared/components/KLINE_CHART.md`。
- **主图定高、副图向下追加**：`height=480` 是主图高度；开 VOL 后总高 590，再加 MACD 为 700，主图不被压缩。缠论结构分组只在传入 `/chan/chart` 数据时显示，默认关闭。
- 默认 3 个月窗口约 59 根日线，MA60 会明确显示「数据不足（需 60 根）」；切换到 6 个月或 1 年即可绘制，不补造均线值。

## 入口与接口

| 页面 | 路由 | 数据接口 |
| --- | --- | --- |
| 行情中心 | `#/market` | `GET /desk/market-overview` |
| 板块行情 | `#/market/boards` | `GET /desk/boards` |
| 板块详情 | `#/market/boards/:boardCode?date=` | `GET /desk/board-members` |
| K 线详情 | `#/market/kline?security=SH:600000` | `GET /desk/kline`、`GET /desk/positions/operations`、`GET /strategies/funnel/api/stocks/{security}/signals`、`POST /vpa/api/chart`、`GET /chan/chart` |

`SecurityTag`、驾驶舱和漏斗中的证券链接统一指向 `/market/kline`。该组件悬停时调用 `GET /desk/security-profile` 展示证券简介（名称、市场、已采集行业、最新收盘/涨跌幅、前复权覆盖、清单来源）；缺失项显示“未采集”，接口失败显示“简介不可用”，不伪造数据。

## 数据来源与口径

- 个股：`quantaxis.stock_day`（不复权日线），按最近覆盖 ≥90% 股票清单的完整交易日计算，避免把未完成的当日采集当作全市场。
- 指数：`quantaxis.index_day`，由 `scripts/import_alpha300_indices.py` 从 NFS Alpha300 `index_daily` 导入；指数日期与个股日期可能不同，页面单独标注。
- 涨跌幅 = 最新收盘 / 上一交易日收盘 - 1。
- 涨停/跌停：主板 10%，创业板/科创板 20%，北交所 30%，主板 ST 5%。
- 大盘评级：上涨占比、涨跌幅中位数、涨跌停差共同计算，范围 1–10。
- 证券简介：`/desk/security-profile` 只读聚合 `stock_list`、`stock_day`、`stock_day_qfq_canonical` 与 `funnel_board_memberships`；悬停时按证券缓存一次，不重复请求，也不会调用外部行情源。
- 前复权快照不足（少于 20 根或接口不可用）时，K 线与驾驶舱快照会**显式**切换为不复权日线，并同时展示原前复权快照覆盖区间、不复权实际日期范围和根数；不静默把不复权数据标成前复权。补齐前复权历史仍需运行采集任务。

## 板块行情

- 入口：`#/market/boards`（列表）与 `#/market/boards/:boardCode?date=`（详情），左导航“板块行情”。
- 接口：`GET /desk/boards`（`board_type=all|industry|concept`、`as_of_date`、`query`、`sort=net_inflow|pct_change|amount|score|members|name`、`order`、`limit`、`offset`、`has_flow=1`、`has_members=1`）与 `GET /desk/board-members`（`board_id` 或 `board_code`、`as_of_date`、`query`、`limit`、`offset`、`sort=code|change_pct|close|amount`、`order`）。
- URL 状态：列表页把类型、快照日、搜索、排序、分页、两个过滤开关写入 query（`type/date/q/sort/order/page/flow/members`），刷新、分享和前进/后退可恢复；详情页把快照日写入 `date`。
- 数据：只读 `funnel_board_definitions` / `funnel_board_memberships` / `board_flow_snapshots` / `trading_calendar_days`，默认最新已完成采集日，可切换近 30 个快照日。
- 口径：默认按主力净流入降序排行（评分被公式封顶在 25–75，会产生并列，不用于主排序）；净流入、成交额单位为元，涨跌幅与净流入占比为百分数。
- 板块成员按 `board_id`/`board_code` 关联（板块名存在历史重名）；成分股使用 `SecurityTag` 展示代码+名称，最新收盘为**不复权** `stock_day`，仅作身份参考，不在本页做复权推断。
- 成分股支持按代码/收盘/涨跌幅/成交额排序，显示“所属行业”（取该证券当日成分股最少的行业板块）；无行情的证券排在最后，缺失项显示“未采集”或 `—`。
- 资金流历史：详情页“资金流历史”卡片展示近 30/60/120 个快照的净流入（亿元），附最新/最大/最小/合计与连续净流入；来源在多个快照返回相同值时标记 `repeated` 并**停止画线**，快照不足标记 `unavailable`，均显示原因。
- 连续净流入：列表新增“连续净流入”列（可排序），从最新快照向前统计正净流入，缺失日中断；来源重复值板块显示 `—`，页脚说明原因。
- 个股所属板块：行情 K 线页新增“所属板块”卡片，按行业/概念分组展示该证券的板块归属、成员数与净流入，点击进入板块详情；无记录/失败时显式空态或错误。
- 节点信息：详情页展示板块 ID/代码/类型、成员与资金流快照 run、采集时刻、来源质量、资金流交易日、覆盖率与新鲜度；列表页展示采集时刻、快照 run 信息与新鲜度横幅。
- 新鲜度：按交易日历判断，交易日 16:30 后仍无当日快照时显示“数据滞后”；选择旧日期显示“历史快照”；交易日历不可用时隐藏提示，不猜测。
- 缺口：无成员/无资金流的板块保留并显示“未采集”/`—`；新浪不提供 `trade_date` 时以快照日为准；资金流质量 `partial` 在页面顶部提示，不当作交易所主力资金真值。
- 状态：loading / empty / error 三态显式展示；切换板块类型、排序、快照日或搜索都会重置分页。
- 测试：`tests/frontend/board-view.test.ts`、`board-detail-view.test.ts`、`board-api.test.ts`、`security-boards-panel.test.ts`；后端见 `tests/test_desk_boards.py`。

## 策略事件面板

- **漏斗时间轴**：读取漏斗模块 `stocks/{security}/signals`，按扫描日倒序展示买入/观察/跳过、综合分、板块和运行状态；点击卡片进入对应漏斗运行详情。不在此页重算评分。
- **VPA 事件日志**：读取 VPA `chart` 的 `analysis.events` 与 `analysis.outlook.alerts`，展示提醒、事件类型、方向、状态、量比和确认日。VPA 至少需要 120 根已完成 K 线，因此日志独立按近一年窗口加载，并在标题中明确实际窗口；上方 K 线窗口不受影响。
- **缠论信号**：复用同一份 `GET /chan/chart`（`freq=D`、`basis=bi`，`adjust` 与上方 K 线实际口径一致），展示结构摘要、最新买卖点与最近 20 条信号（观察日/确认日/类型/方向/状态/触发价/失效价/强度）。状态按 `dt_confirm ≤ 最后一根已完成 bar` 判定，待确认信号明确标注；不调用重的 `/chan/insight`，不伪造概率。
- 缠论结构计算窗口至少回溯 730 天（若用户窗口更早则用用户起点），只展示当前 K 线窗口内的结构；卡片标题写明实际结构窗口与复权口径。
- 三个面板都保持 loading/empty/error 三态；VPA 422 或快照不足时显示明确原因，不伪装成“没有事件”。

## 自热股票标签

- 行情中心股票列表新增“自热股票”标签，复用 VPA `GET /vpa/api/hot?limit=30&window_days=90`，不重复实现排序。

## 趋势榜 / 趋势启动榜

- 入口：行情中心标签栏“趋势榜”，二级切换“中期趋势（60 日）”和“趋势启动（20 日）”。
- 接口：`GET /desk/trend-ranking?board_kind=long_60|launch_20&board=&limit=&offset=&min_score=&strong_only=`。
- 组件：`components/market/TrendRankingPanel.vue`；证券统一使用 `SecurityTag`，表格外层 `scroll-x`。
- 数据：只读 `trend_daily_scores` / `trend_daily_runs` 最新成功运行；不在页面请求内计算全市场。
- 口径：三因子（对数价格斜率×R²、Kaufman ER、均线结构）、1%/99% 缩尾、截面百分位、3 日 EMA、75/65 滞回。
- 状态：loading / empty / error / stale 显式展示；无运行结果显示“尚未计算”，不渲染空表。
- 北交所从“全部”剔除，只在“京证A股”单独排名。
- 趋势分是各自股票池内百分位，不是投资建议；ST 和股票池为当前截面，不是历史 PIT。
- 详情与参数见 `doc/trend/`。
- 数据口径：`account_operations` 近 90 天 `position_open/position_close` 次数 + `vpa_security_views` 近 90 天查看次数；分数由 VPA 统一计算。
- 行情中心点击任意股票（自热表或普通表）都会调用 `POST /vpa/api/views`，与 VPA 共用同一份查看记录。
- 自热列表是研究快捷入口，不是选股推荐；显示热度分、持仓操作、查看次数、最近活动、最新收盘。

## 明确不可用字段

涨速、换手率、量比、流通股、流通市值、市盈率当前没有统一口径的数据源，页面显示 `—`，不伪造数值。

## 空态与错误

- 概览接口失败显示错误与重试。
- 最新交易日覆盖不足 90% 时使用上一完整交易日，并通过警示条和 `coverage` 字段说明。
- 指数缺失时卡片显示“指数数据未采集”。

## 验证

```bash
npm --prefix frontend test
npm --prefix frontend run build
python -m unittest tests.test_desk_api
```

浏览器验收：`#/market`、`#/market/kline?security=SH:600000`、`#/market/kline?security=SZ:300390`（确认漏斗时间轴与 VPA 事件日志位于 K 线下方）、`#/market/boards`、`#/market/boards/hangye_ZG87`（确认 URL 状态、节点信息与成分股排序）。

2026-11-11：新增“自热股票”标签和行情中心查看记录写入；`tests/frontend/market-hot.test.ts` 覆盖标签加载与 `POST /vpa/api/views`；Playwright 实测标签列表 7 行、点击后跳转 K 线且 views 接口 200。

2026-11-14：K 线改为“主图定高 + 副图向下追加”，新增缠论结构工具箱分组与轻量“缠论信号”卡片；`tests/frontend/kline-chart.test.ts` 覆盖 480→590→700 高度，`tests/frontend/chan-signal-card.test.ts` 覆盖正常/待确认/空/错误；Playwright 实测见 `samples/chan-kline/`。
