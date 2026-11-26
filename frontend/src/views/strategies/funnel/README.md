# 漏斗选股（frontend）

## 职责

统一前端内的漏斗策略页面：发起研究扫描、查看预检与扫描记录、扫描详情、个股行情与模型版本。页面只做展示与请求编排，选股规则、评分和快照仍由后端 `QAStrategy/funnel` 与 `QASU/funnel` 负责。

## 入口

| 路由 | 文件 | 说明 |
| --- | --- | --- |
| `#/strategies/funnel` | `FunnelView.vue` | 参数表单、预检、扫描记录 |
| `#/strategies/funnel/runs/:id` | `FunnelRunView.vue` | 运行状态、买入/观察双 tab、候选分页、日志轮询、取消 |
| `#/strategies/funnel/positions` | `FunnelPositionsView.vue` | 全局回测持仓任务、账户权益/持仓（证券统一用 `SecurityTag`）、K 线新鲜度、监控与刷新 |
| `#/strategies/funnel/stocks/:security?run=` | `FunnelStockView.vue` | 快照行情、日/周 K 线、MA/BOLL + VOL/MACD/RSI/KDJ、漏斗历史时间线、快照证据 |
| `#/strategies/funnel/models` | `FunnelModelsView.vue` | XGB 训练、注册表、指标、激活与 reload |

API：`src/api/strategies/funnel/index.ts`，全部经共享 `request/post`。

## 数据来源与契约

- 服务：18089 主后端内的漏斗适配器，路径 `/strategies/funnel/api/*`；开发由 Vite 19091 代理，生产由 Nginx 代理。不再使用 18091。
- 提交扫描：`POST /runs`，请求体 `{as_of_date, target_date, budget_yuan}`；HTTP 202 仅代表受理。
- `GET /api/defaults` 返回 `latest_trade_date`（交易日历中 ≤ 今天的最近交易日）；页面把“目标观察日期”默认设为该日期，两个日期控件均禁选晚于今天的日期。`as_of_date` 仍取最新快照日期，不因目标日改变；目标日只是元数据，不改变扫描使用的行情。
- 扫描状态、候选、日志均来自后端仓库；页面不计算候选或评分。
- K 线：`GET /api/stocks/:id/bars?adjustment=qfq|raw&limit=300&run_id=`，默认前复权，成交量字段 `volume` 在页面映射为图表 `vol`。
- 个股摘要：`GET /api/stocks/:id/summary?run_id=`；历史时间线：`GET /api/stocks/:id/signals`；单次快照：`GET /api/stocks/:id/signals/:run_id`。
- 模型训练：`POST /api/models/train` 202 受理；`GET /api/training` / `GET /api/training/:id` 轮询状态；`POST /api/models/:version/activate` 激活；`POST /api/models/reload` 重新加载当前 manifest。
- 训练窗口：`GET /api/models/train/window?as_of=` 返回可用交易日、可行上限与推荐的 `train_days/valid_days/test_days/gap_days/horizon`；训练请求可覆盖这些字段。页面展示当前模型的训练/验证/测试区间，允许在推荐值基础上微调。
- 预检中 `components[].status` 与 `blocking_reasons` 原样展示；`ready=false` 时仍允许查看组件，但界面明确提示未通过。

## 状态处理

- 加载：`PanelCard` 骨架；错误：`ApiError` 文案 + 重试；空：显式空态。
- 运行中：每 5 秒轮询运行状态与日志；日志按 `sequence` 去重追加，最多保留 800 条。
- 取消：`POST /runs/:id/cancel`，受理后重新拉取状态。
- 日志入口：扫描记录每行有“查看日志”按钮，顶部活动运行提示有“查看运行日志”；详情页头部按钮滚动到日志面板，不依赖用户猜测整行可点。
- 重复提交：后端返回 409 时显示中文提示，并自动打开当前活动运行的详情页。
- 默认 tab：买入为 0 且观察大于 0 时自动打开“观察候选”，不把有效观察结果展示成空表；排序支持排名、得分、潜力。
- 列表每 15 秒刷新最近 20 条记录，运行中的详情页继续按 5 秒轮询状态与日志。
- 列表页“前向回测统计”展示跨运行汇总；详情页“前向跟踪统计”展示单次运行；两者均展示胜率/平均收益/中位/盈亏比/超额胜率与 pending 计数，支持刷新；T+1 入场，未成熟不按 0 收益统计。
- 详情页同时显示“严格 PIT 审计通过/未通过”及阻塞原因；未通过的数据不会进入严格统计。
- 候选行提供“加入回测持仓”，弹窗展示 QFQ 计划、账户 funnel_paper、自动风险仓位；提交后生成限价入场/止盈限价/止损触发市价任务。
- 候选表在“行业”后展示“建议入手价 / 止损价 / 止盈价”三列，取自后端写入的 `details.adjusted_price_plan`（`entry_price` / `stop_loss` / `target_price`），前端只格式化不换算；保留两位小数，缺失或旧运行未存计划时显示 `—`。表下注明该三价为前复权（QFQ）研究口径、非可成交价。
- “回测持仓任务”表展示状态、数量、计划价、成交/退出/已实现；支持取消待成交任务和“刷新持仓K线”（15/30/60min）。
- “账户持仓”与“持仓任务”的证券列统一使用共享 `SecurityTag`，显示代码 + 名称（名称来自账户持仓文档或 `stock_list`，缺失时显示“名称未采集”）；悬停调用 `GET /desk/security-profile` 展示市场、已采集行业、最新收盘/涨跌幅、前复权覆盖与清单来源，接口失败时显示“简介不可用”，不展示假数据。
- 每行“依据”打开买入依据抽屉：信号时间、来源运行、扫描日、模型/参数/校准版本、研究准入、买入理由原文、评分、计划与复权锚点；旧任务在读取时从 `funnel_scan_candidates` 关联补齐。
- 页面显示“更新于”时间，并在空闲时每 30 秒自动刷新；提交/监控进行中不叠加刷新。
- 日志轮询失败不伪造成功，保留最后一批日志，运行状态以 `/runs/:id` 为准。

## 验证

```bash
npm --prefix frontend test
npm --prefix frontend run build
```

浏览器：打开 `#/strategies/funnel`，确认预检、发起扫描与记录列表；进入 `#/strategies/funnel/runs/<id>` 查看候选与日志。18089 不可用时页面显示代理错误，不显示假数据。

2026-11-09：新增 `tests/frontend/funnel-view.test.ts` 与 `test_run_view` 覆盖行内“查看日志”、活动提示“查看运行日志”、409 自动跳转和“买入为 0 时默认观察 tab”；全量前端 114 项测试通过，`npm --prefix frontend run build` 通过。

2026-11-12：账户持仓证券列修复为代码 + 名称，任务表与买入依据抽屉统一使用 `SecurityTag`；新增 `tests/frontend/funnel-positions-view.test.ts` 断言持仓显示名称，`tests/frontend/security-tag.test.ts` 覆盖悬停简介接口与缺失态；`tests/QASU/test_market_repository_security_profile.py` 与 `tests/test_desk_api.py` 覆盖只读简介聚合和路由。

## 已知限制

- 训练入口已暴露，但训练完成不等于生产准入；模型页展示 OOS AUC/RankIC 和失败记录，不自动把弱模型伪装成强模型。
- 小时线当前不可用；周线由日线重采样。
- 候选字段按后端原样展示，页面不推断行业或收益。
- 目标日期不代表收益预测或交易授权。
