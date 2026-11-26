# 驾驶舱（cockpit）

聚合视图，只组合各业务模块 `src/api/*` 的公开函数，不新建数据访问、不做策略或采集计算。

## 面板与数据来源

| 面板 | 接口 | 说明 |
| --- | --- | --- |
| 顶部就绪条 | `GET /readiness` | `status` / `environment` / `mongodb_database` |
| 证券总数 / 日线记录 / 前复权记录 / 采集任务 | `GET /desk/overview` | `counts` 为估算值，接口用 `counts_estimated` 标记 |
| **信号消息** | `GET /signals/messages?limit=8` | 最近投递的消息、未读数、逐来源覆盖；「检查信号」调用 `POST /signals/refresh` |
| **行情概览** | `GET /desk/market-overview?limit=1` | 全市场广度、涨跌停、涨跌幅分布、大盘评级、指数卡片 |
| 定时任务 | `GET /scheduler/jobs` | 任务 id、名称、下次运行时间 |
| 采集流水 | `GET /data/collection/tasks` | 最近 8 个任务，显示中文任务名称（不显示 task_id），点击打开 `TaskDrawer` |
| 账户概览 | `/qifi*` 账户列表 | 只显示账户数量，明细在「账户分析」 |

## 信号消息（2026-11-15 起）

首页最上方展示最近接收的信号消息，来源是 `QAStrategy/signals` 的投递结果：

1. 每条消息显示渠道（缠论 / VPA / 止损止盈 / 漏斗）、类型、严重度、证券代码+名称、
   投递范围（持仓/自选/其他）、信号自身日期与数据日，以及触发价/关注度/盈亏等关键数值。
2. 未读消息有蓝点与「N 条未读」；点击「查看」标记已读并跳到对应策略页
   （缠论会带上 `?security=SH:600018`）。
3. 来源标签显示每个来源的数据日、消息数与状态（可用/部分/降级/不可用/跳过/已关闭），
   悬停可见说明；VPA 数据日落后时明确标「降级」，不伪装成当日信号。
4. 「检查信号」是唯一会写库的按钮：二次确认后调用 `POST /signals/refresh`，
   写入共享 dev 库的 `signal_messages`，不下单、不改持仓。
5. 页面每 60 秒只读轮询一次消息列表；不会自动触发投递。
6. 消息按「信号管理」中开启的渠道/类型/范围显示；关闭的类型不会出现在首页
   （历史消息仍保留在 `signal_messages`），接口同时返回 `display_filter` 便于核对。
7. 消息为空、接口失败、部分来源不可用时分别显示空态、错误原文与来源状态，不合并为「正常空表」。

## 行情概览（2026-11-06 起替代原「行情快照」）

原面板只画 `SZ:000001` 单只股票的日线，看不出市场整体状态，已替换为全市场概览。展示内容：

1. **大盘评级**：`rating.score`（1–10）、`rating.advice`，以及上涨占比、涨停、跌停三个输入项；分数 ≥6 红、≥4 黄、其余绿。
2. **指数卡片**：`indices[]`（上证 / 深证 / 北证50 / 创业），收盘、涨跌幅与 60 日迷你走势；`available=false` 显示「指数数据未采集」，不补造行情。
3. **涨跌家数**：`universe.up/down/flat` 比例条（红涨绿跌），并列 `limit_up` / `limit_down` 与 `median_change_pct`。
4. **涨跌幅分布**：`distribution[]` 11 个分桶的柱状图，同时给出「昨日涨停今日平均」（`yesterday_limit_up.average_change_pct`）。
5. **口径脚注**：`as_of`、`coverage.bars / stock_list / ratio`、`coverage.status`（完整/部分）、`fallback_reason`，以及指数日期与个股日期不一致的提示。

### 状态处理

- 加载 / 错误：由 `PanelCard` + `StateBlock` 统一呈现，错误原文可见并可重试。
- 空：`universe.total === 0` 时显示「最近交易日没有可用的全市场行情」，不画 0 值图表。
- 部分覆盖：`coverage.status === 'partial'` 时在面板顶部显式告警，并保留脚注中的覆盖比例。
- 缺失指数：单卡显示「指数数据未采集」，不影响其它卡片。

### 数据口径（沿用后端 `QASU/desk/market_repository.py`）

- 涨跌幅 = 最新收盘 / 上一交易日收盘 - 1，基于 `stock_day` 不复权价。
- 涨跌停按主板 10%、创业板/科创板 20%、北交所 30%、主板 ST 5% 判定。
- 大盘评级由上涨占比、涨跌幅中位数与涨跌停差计算，范围 1–10。
- 概览优先使用覆盖 ≥90% 股票清单的完整交易日，避免把不完整采集当作全市场。
- 指数来自 Alpha300，与个股 `stock_day` 日期不同（当前指数最新 2026-10-23、个股 2026-11-05），面板并列展示但不作同期比较。
- 涨跌幅分布的首尾档是后端分桶：`涨停` 档包含真实涨停与涨幅 >8% 的个股，因此可能与 `universe.limit_up` 计数不同；面板脚注已注明，未在前端改写数值。

## 验证

```bash
npm --prefix frontend test    # tests/frontend/cockpit-market-pulse.test.ts、cockpit-view.test.ts
npm --prefix frontend run build
```

- `cockpit-market-pulse.test.ts`：正常数据、指数缺失、部分覆盖 + 回退原因、无数据四个分支。
- `cockpit-view.test.ts`：面板替换后的正常渲染、无行情空态、接口错误三态。
- 浏览器验收：`http://127.0.0.1:19091/`（Vite 19091 + 后端 18089），2026-11-06 截图记录见交付说明。

## 已知限制

- 行情概览的「昨日涨停今日平均」样本来自真实收盘价，不含盘中数据。
- 涨速、换手率、量比、流通市值、市盈率仍为未采集（`unavailable`），驾驶舱不展示这些字段。
- 指数滞后于个股行情，属于采集覆盖问题，不在前端补齐。
- cockpit 不再内嵌 K 线；单只证券走势见「行情中心 / K 线详情」。
