# 漏斗：接口与页面

## 职责与执行逻辑

`handlers.py` 提供 `/strategies/funnel` 页面及 API；页面资源位于 `web/`：

- `web/index.html`：扫描列表页（发起扫描、预检、扫描记录、最新候选预览）；`/strategies/funnel/history` 为同一列表页的兼容别名。
- `web/run.html`：扫描详情结果页（运行摘要、候选筛选/排序/分页、候选详情抽屉、运行日志流）。
- `web/app.css`：两个页面共享样式。

接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/defaults` | 最新完成/部分完成的行情快照日期 |
| GET | `/api/preflight?as_of_date=` | 四层 live 输入预检 |
| POST | `/api/runs` | 提交研究扫描；202 仅表示受理 |
| GET | `/api/runs` | 最近 20 次扫描，附 `signal_counts` |
| GET | `/api/runs/{id}` | 单次运行生命周期与结果摘要 |
| GET | `/api/runs/{id}/summary` | 候选信号/状态计数、平均分、板块分布 |
| GET | `/api/runs/{id}/candidates` | 候选分页；支持 `signal`、`q`、`sector`、`sort`、`offset`、`limit` |
| GET | `/api/runs/{id}/candidate?security_id=` | 单只候选完整证据 |
| GET | `/api/runs/{id}/logs?after=&limit=` | 增量日志读取，返回 `items/next/latest/available` |
| GET | `/api/runs/{id}/logs/stream?after=` | SSE 日志流；终态发送 `event: done` |
| GET | `/api/runs/{id}/backtest?signal=&horizon=` | 单次运行的前向跟踪统计 |
| GET | `/api/backtest/summary?run_id=&signal=&horizon=&start=&end=` | 跨运行汇总（胜率/均值/中位/盈亏比/超额） |
| POST | `/api/backtest/refresh?run_id=` | 严格 PIT 审计通过后重新计算并保存该运行 |
| GET | `/api/runs/{id}/pit` | 单次运行的严格 PIT 审计（只读） |
| GET | `/api/pit/audit?as_of_date=` | 某日期的数据源 PIT 审计（只读） |
| GET | `/api/positions/accounts` | `funnel_paper` 等回测账户余额/可用 |
| GET | `/api/positions?run_id=` | 回测持仓任务列表 |
| POST | `/api/positions` | 创建计划价限价入场任务 |
| POST | `/api/positions/{id}/cancel` | 取消待成交任务 |
| POST | `/api/positions/monitor` | 立即执行一次成交/止盈止损监控 |
| POST | `/api/positions/refresh-bars` | 强制刷新持仓股 15/30/60min K 线 |
| POST | `/api/runs/{id}/cancel` | 本地运行请求取消（检查点生效）；脱离进程的残留运行立即终态 |
| GET | `/assets/{name}` | 页面共享 CSS/静态资源 |

`funnel_scan_logs` 按 `run_id + sequence` 唯一追加；任务在排队、预检、四层加载、评分进度、终态各写一条，页面默认用 EventSource 流式读取，断开后回退增量轮询。

接口仅校验请求、在受控 executor 调用注入管理器并映射 HTTP/业务状态。POST 接收不等于业务成功；缺失和未实现显示 unavailable/unsupported，正常无候选单独显示。GET 不取消任务。错误保留原文，缺失数值显示 -。页面不触发交易。

## 迁移自千股千策的页面结构

- 列表页对应“扫描记录 + 最新候选总览”，状态、日期、买入/观察/跳过计数直接来自 `funnel_scan_runs` / `funnel_scan_candidates`。
- 详情页对应“扫描报告 + 买入/观察候选表 + 候选详情 + 日志”，保留：
  - 综合、宏观、板块、基本面、技术、概率、执行、排序、潜力评分；
  - 入选依据、复权价格规划、技术指标、风险/容量/分层、因子证据日期；
  - 研究近似与“信号 ≠ 下单 ≠ 成交”的显式提示。
- 原系统的采纳、观察执行、模拟盘与本系统当前范围无关，未迁移，也不伪造对应按钮或状态。

## 验证逻辑

覆盖页面、参数/JSON 错误、404、405、分页上限、202 与最终业务状态、候选筛选/详情、日志游标与页面资源。真实 Chrome 已验收列表页、5,048 候选详情页、候选抽屉和日志控制台；浏览器观察不能替代完整因子/策略验证。

在仓库根目录执行：

```bash
python -B -m unittest discover -s tests -t .
```

2026-11-04：新增列表/详情页、`funnel_scan_logs`、增量日志接口与 SSE；80 只有界真实扫描 `c448ed32...` 完成，76 只评分、12 watch、0 buy，日志 11 条完整流式推送。全量 11-03 结果 `5b7e85ec...` 仍为 5,048 候选 / 40 watch。

failed/cancelled/unavailable/unsupported 的候选数显示 -，空态说明执行失败、取消或数据不足；已有中间行注明仅供排查。completed/partial 才统计保存结果中的候选，partial 使用独立提示。默认建议日期未经交易日历认证；指定验收日期须人工明确设置。
