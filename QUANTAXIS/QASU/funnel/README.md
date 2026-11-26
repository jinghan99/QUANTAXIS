# 漏斗：研究记录保存

## 职责与执行逻辑

`repository.py` 保存 funnel_scan_runs 与 funnel_scan_candidates；构造只保存连接引用，initialize 才显式建立索引。

使用已配置共享 quantaxis 库，仅写 dev/research 记录。运行以 run_id 标识，候选以 run_id+security_id 唯一。active_key 唯一约束防止并发活动运行，候选原子 setOnInsert；终态释放活动键，保留历史。不得写 stock_day、财务或真实账户。写入前须取得对应授权；读取有 15 秒超时。

运行文档额外保存 `instance_id`、`heartbeat_at` 与 `stale_reason`：`heartbeat` 只刷新存活时间，不声明评分进度；`finalize` 把脱离进程的非终态运行（取消或异常）落到终态并释放 active_key；`expire_stale` 按心跳超时批量标记 failed/StaleRun，供启动恢复和看门狗调用。终态运行不会被再次改写。

## 每日采集与扫描调度

`QUANTAXIS/QASU/daily_schedule.py` 在 `--enable-collection` 启动时默认注册每日任务（可用 `QA_ENABLE_DAILY_COLLECTION_JOB=0` 关闭）：板块 16:20、基准 16:25、财务 16:30、指数 16:40、漏斗 420 日行情 16:45；`funnel_daily_scan` 在 17:00–23:30 每 30 分钟尝试一次。

- 只有最新完整快照日期等于最近已收盘交易日时才提交扫描；快照过期返回 `stale`，不重扫旧数据。
- 同一 `as_of_date` 已有 completed/partial 运行时返回 `skipped`，避免重复扫描；运行中并发由 `active_key` 拒绝。
- 预算默认 `100000`，可用 `QA_FUNNEL_DAILY_BUDGET` 覆盖；提交结果写入 `funnel_scan_runs` 并可在页面查看。

2026-11-09 验证：后端以 `--enable-collection` 且未设置环境开关启动后，`qascheduler.jobs_dev` 包含 `stock_daily_incremental`、`funnel_bars_daily`、`funnel_board_daily`、`funnel_benchmark_daily`、`funnel_financial_daily`、`funnel_daily_scan`、`trading_calendar_daily` 等 11 个任务；不再因缺少环境变量而移除每日任务。`tests.test_daily_schedule` 22 项通过，覆盖 stale 跳过、同 as_of 幂等、并发冲突跳过与 17:00 首次触发。

## 回测持仓任务与盘中 K 线

`paper_positions.py` 管理专用回测账户 `funnel_paper`（初始 100,000 元，`model=backtest`），只做研究记账，不接真实交易：

- 入场：候选 QFQ 计划按 as_of 的 `raw_close/qfq_close` 转为 RAW 后，以下一交易日起的买入限价挂 3 日；`low <= entry_limit` 才成交；
- 止盈：RAW 卖出限价，`high >= target` 成交；
- 止损：触发市价，`open <= stop` 按开盘、否则 `low <= stop` 按 stop；跌停/停牌不卖，任务保持 open 并记录 blocked；
- T+1：入场当天不判断退出；同日止盈/止损都触发时止损优先；
- 仓位：账户权益风险 1% + 单票 20% 上限 + 可用资金 + 整手 100 股；
- 费用：佣金 3bp/最低 5 元、卖出印花税 5bp；
- 状态：`pending_entry/open/closed/cancelled/expired`；唯一键 `(run_id, security_id, account_cookie)`。

集合：`funnel_position_tasks`（任务）、`funnel_intraday_backfill`（每日首次 60 交易日回补标记）。任务在创建时保存 `decision` 快照（`reasons`、`scores`、`model_version`、`calibration_version`、`parameter_version`、`layers_passed`、`capacity_pass`、`sector`、`industry`、`price_plan`、`adjustment_anchor` 等）；旧任务在 `list_tasks` 读取时按 `run_id + security_id` 从 `funnel_scan_candidates` 关联补齐，不修改原任务。

盘中 K 线：`held_intraday_bars` 每 15 分钟运行，范围是回测账户 + 实盘账户持仓 + `pending_entry/open` 任务证券：

| 时间 | 更新 |
|---|---|
| 09:45、10:15…11:15、13:15…14:45 | 15min |
| 10:00、10:30、11:00、11:30、13:30、14:00、14:30、15:00 | 15min + 30min |
| 10:30、11:30、14:00、15:00 | 15min + 30min + 60min |

每次首次触及某级别时回补 60 个交易日，之后 15min 增量 5 日、30/60min 20 日；`stock_min` 按 `type` 存 15/30/60min。任务失败/冲突写回执，不静默跳过。17:45 日终监控兜底。手工“刷新持仓K线”走同一任务并强制提交三档。

2026-11-10 实测：创建 `funnel_paper` 100,000 元；SH:600018/600377 任务为 `pending_entry`（3500/1400 股），手动刷新为 3 个持仓证券提交 15/30/60min 任务（60 日回补），`stock_min` 已写入 15min/30min/60min 数据。

## 前向回测保存

`backtest_repository.py` 保存 `funnel_backtest_trades` 与 `funnel_backtest_runs`：

- `funnel_backtest_trades` 以 `(run_id, security_id, horizon, entry_date, exit_date, cost_version)` 唯一，重复刷新只更新收益/状态，不新增重复交易；
- 保存 `status`（matured/pending/suspended/limit_up_entry/no_exit_bar）、入场/出场日与价格、净收益、基准收益、超额收益、信号、模型/参数版本、行业/周期；
- `funnel_backtest_runs` 记录每次刷新范围与汇总，保留审计；
- `funnel_pit_audits` 按 `(run_id, as_of_date)` 保存严格 PIT 审计回执（组件状态、阻塞原因、审计时间），每日 17:30 与回测刷新前写入；
- 只读行情来自 `stock_day`、`stock_day_qfq`（`dev-qfq-canonical`）与 `funnel_benchmark_klines`，不写行情或账户集合。

主策略与跨模块链路见 [QAStrategy/funnel/README](../../QAStrategy/funnel/README.md)。

## 验证逻辑

覆盖显式初始化、冲突不覆盖、原子候选写入、终态释放与超时，以及心跳只刷新存活、finalize 只处理非终态、expire_stale 释放 active_key 的契约。mock 只验证契约；实际写入必须由浏览器/HTTP 运行后对 MongoDB 记录和索引读回证明。

在仓库根目录执行：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QASU/funnel -t . -p "test_*.py"
```

2026-11-02 收尾：工作区 56 项漏斗测试及 16 项既有启动回归通过。先前 SH:600000 的 1,653 根真实窗口只读推理证据保留。预检已移除全库覆盖聚合，未测得指标为 null；真实 Chrome 扫描终态 unavailable/blocked、候选文档 0、业务未成功，模型组件 available。完整四层输入适配和实际评分仍未完成。各阶段边界、命令与原文证据见主策略 README 和 source_manifest.json。

## 输入快照保存（P1）

`input_snapshot.py` 提供 `InputSnapshotRepository`，把已校验的 `RunContext`/`MarketInput`/`StockInput` 冻结到隔离集合：

- `funnel_input_snapshots`：快照元数据、市场层、参数哈希、来源和审计计数。
- `funnel_input_stocks`：逐证券契约，包含 200 根 QFQ bar、板块/基本面/概率/证据。

写入由 `run/write_funnel_input_snapshot.py` 显式触发；读取由 `QUANTAXIS/QAFetch/funnel/inputs.py:MongoSnapshotInputs` 完成。快照 ID 隔离，不写入或覆盖 `stock_day`、`stock_day_qfq`、账户或真实行情集合。

2026-11-02 已验证：`funnel-input-2026-11-02-parity-v1`（493 只）从 Mongo 快照重跑，与同一输入的源 PG 扫描在 493 个 `security_id` 上 `signal/scores/reasons` 0 差异。

## MongoDB 原生数据采集

- `bar_collection.py`：TDX RAW/QFQ 260 根窗口写入 `funnel_bars` 与 `funnel_bar_snapshots`，按 `(snapshot_id, security_id, date, adjustment)` 唯一，不写共享 `stock_day`/`stock_day_qfq`。
- `board_data.py`：Sina 板块定义、当前成员写入 `funnel_board_definitions`、`funnel_board_memberships`。
- `benchmark.py`：`funnel_benchmark_klines`。
- `financial.py`：`funnel_financial_reports`，含 `publish_date_estimate`/`regulatory_deadline_estimate`。
- `daily_jobs.py`：供定时任务调用的板块/基准/财务作业组合。

入口：`run/collect_funnel_bars.py`、`run/collect_board_data.py`、`run/collect_benchmark.py`、`run/collect_financial.py`。定时任务由 `daily_schedule.py` 注册，后端设置 `QA_ENABLE_DAILY_COLLECTION_JOB=1` 后启用。
