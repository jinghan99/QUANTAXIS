# MongoDB 原生漏斗数据层证据（2026-11-03）

## 目标

- 漏斗行情、板块、基准、财务全部进入 MongoDB，不再依赖源 PostgreSQL。
- 采集使用正式 QAFetch/QASU 模块和现有 TDX/Sina/Tencent 源；不写共享 `stock_day`/`stock_day_qfq`。
- 定时任务在每个交易日收盘后更新。

## 已落地集合

| 集合 | 内容 | 幂等键 |
|---|---|---|
| `funnel_bars` | RAW/QFQ 260 根窗口 | `(snapshot_id, security_id, date, adjustment)` |
| `funnel_bar_snapshots` | 快照元数据/状态/证券数 | `_id=snapshot_id` |
| `funnel_board_definitions` | Sina 板块定义 | `_id=board_id` |
| `funnel_board_memberships` | as-of 板块成员 | `(as_of_date, board_id, security_id)` |
| `funnel_benchmark_klines` | `tencent:sh_comp` 日线 | `(benchmark_id, bar_time)` |
| `funnel_financial_reports` | TDX 财务报告 | `(security_id, report_date, source)` |
| `board_flow_snapshots` | Sina 真实板块资金流 | 既有唯一键 + run_id/active |

## 实际采集

- 板块：335 个定义、19,247 条 2026-11-03 成员，run `bd_2064a86550a9422fa046fdb102c8bc7d`。
- 板块资金：318 个板块，run `bf_bb3f8b64876942a98dcada69a3cc8bc6`，`source_quality=partial`（Sina 无权威交易日）。
- 基准：282 根，2025-09-01..2026-11-03，最新 close 3608.10。
- 财务：44,180 条，8 个季度（2024-12-31..2026-09-30）；`publish_date_estimate` 按监管截止日推导。
- 行情：全市场快照 `80ff3da93db44021b45a7db0e16b9f52`，5,578 只成功、2 只失败，RAW/QFQ 各 1,542,902 条，2025-09-01..2026-11-03。
- 2 只有效失败（无窗口内日线/新上市或停牌），不影响快照可用性；快照状态 `partial`，reader 接受 `security_count>=50`。

## 命令

```bash
python run/collect_funnel_bars.py --start-date 2025-09-01 --end-date 2026-11-03 --workers 8
python run/collect_board_data.py --source sina --board-types industry,concept
python run/collect_benchmark.py --benchmark tencent:sh_comp --start 2025-09-01 --end 2026-11-03
python run/collect_financial.py --source tdx --count 8
python run/check_funnel_data.py --as-of 2026-11-03
```

Mongo 扫描：

```bash
python run/start_funnel_scan.py --source mongo --as-of 2026-11-03 --limit 6000 \
  --board-flow-mode snapshot --board-flow-source sina \
  --technical-window 0 --technical-minimum-bars 200 \
  --profile-mode computed --volume-ratio-mode kline \
  --fundamental-mode external --decision-time 2026-11-03T23:59:00+08:00
```

## 定时任务

`QUANTAXIS/QASU/daily_schedule.py` 注册；后端 `--enable-collection` 且 `QA_ENABLE_DAILY_COLLECTION_JOB=1` 时启用：

- 16:10 日线增量（TDX universe）
- 16:45 `funnel_bars` 420 天快照
- 16:20 板块定义/成员/资金流
- 16:25 Tencent 基准
- 16:30 TDX 财务

## 测试

- 全量：`Ran 306 tests ... OK (skipped=2)`。
- 新增覆盖：板块源/分页/身份、Mongo 幂等/失活、基准解析、财务字段/披露估计、funnel bars 唯一键/窗口校验、Mongo 原生 reader、定时任务注册。

## 全市场 Mongo 原生扫描

- run_id：`funnel-mongo-2026-11-03-20261103230933`
- 结果：`source=MongoDB quantaxis funnel collections`、`source_mode=mongo`、`universe_version=mongo:2026-11-03:top_amount:6000`
- 状态：`partial`（5 只输入不可用，不是执行失败），质量检查 `ok`
- selected / loaded：5,053 / 5,048
- signal：`0 buy / 40 watch / 5,008 skip`
- 板块：191 个选中板块，成员快照 2026-11-03，真实板块资金 `snapshot/sina/after_close`
- 关键输入不可用：1 只无已披露财务报告，4 只无板块成员；逐只保留原因。
- 证据：`samples/funnel/funnel-mongo-2026-11-03-20261103230933/result.json` 与 `summary.md`

Top watch：

| signal | security_id | name | sector | total |
|---|---|---|---:|---:|
| watch | SZ:300390 | 天华新能 | 锂矿 | 54.4772 |
| watch | SZ:000603 | 盛达资源 | 有色金属矿采选业 | 53.6855 |
| watch | SZ:300438 | 鹏辉能源 | 电气机械和器材制 | 52.0291 |
| watch | SZ:301292 | 海科新源 | 化学原料和化学制 | 49.8781 |
| watch | SH:600398 | 海澜之家 | 参股金融 | 50.2533 |

有界 200 只对照：`funnel-mongo-2026-11-03-20261103230812`，`completed`，187 个候选，`universe_version=mongo:2026-11-03:top_amount:200`。

## 已知限制

- Macro 层使用源周期板块名，而板块定义/成员来自 Sina 行业/概念名；因此多数候选 `macro=40.0`，`phase=early_cycle`。这不是数据缺失，但 taxonomy 与源策略不完全一致。
- `status=partial` 由 5 只输入不可用导致；没有静默回退。
- 财务 `publish_date_estimate` 是监管披露截止日，不是公告原文；读取端已标记。
- 共享 `stock_day` 的历史冲突仍按既有 immutable 规则保留；漏斗使用独立 `funnel_bars`，不覆盖共享行情。
- 全量 `funnel_bars` 每日快照约 300 万条，当前未自动清理旧快照；长期运行需确认保留策略。
- 定时任务已注册但未启动后端服务；需以 `--enable-collection` 且 `QA_ENABLE_DAILY_COLLECTION_JOB=1` 运行授权实例才实际触发。


## 调度器真实验证（2026-11-03 23:40+）

- 专用调度入口：`run/run_funnel_scheduler.py`，不启动 Tornado，不连接 PG。
- 真实 APScheduler 注册 5 个 cron：16:10 / 16:20 / 16:25 / 16:30 / 16:45 Asia/Shanghai。
- 真实短延迟触发 benchmark：`bm_b0c796a0917b438680bb374c578d2364`，`created_at=2026-11-03T15:40:56Z`，`saved_count=276`。
- 真实短延迟触发财务：`fin_0f7edb3221864d7f90f8154fcdc741a5`，`created_at=2026-11-03T16:25:24Z`，`saved_count=44182`，8 个季度。
- 真实短延迟触发日线任务：3 天回看窗口 `f05497126d3a41a789e036e06ad35a01`，**5,580 处理 / 5,577 成功 / 3 失败**，`finished_at=2026-11-03T16:22:40Z`；逐证券 `rows=2`、`last_date=2026-11-03`。
- 3 个失败均为源侧无日线/重复除权事件：`BJ:920085`、`SH:688827`、`BJ:920222`；未伪造。
- 共享 `stock_day` 与 `stock_day_qfq` 已读回 2026-11-03（SH:600000、SZ:000001、SZ:002961、SZ:300400、SZ:301571、BJ:920000）。
- 首次 10 天窗口因历史 immutable 冲突导致 `succeeded=0`；改为 3 天后本次真实验证成功。随后确认 3 天窗口在次日仍会包含已写入的历史日期，最终默认改为 **0 天（仅当天）**，避免再次冲突；0 天窗口已通过单元测试，下一次 16:10 真实执行。
- 最终调度器进程 PID `2926`（2026-11-04 14:16 服务重启后以 setsid 重新拉起）；`ss -tnp` 过滤该 PID 的 `15432` 连接结果为 `no_pg_connection`，仅有 27017 Mongo 连接。
- 日线增量最终为“仅当天”（0 天回看）；`funnel_bars` 独立任务仍保留 420 天窗口。
- 调度器已注册 5 个工作日 cron，下一次真实触发为 2026-11-04 16:10 Asia/Shanghai（仅当天）；16:20 板块/资金流，16:25 基准，16:30 财务，16:45 漏斗行情。
- 板块/资金流的真实 cron 触发安排在 2026-11-04 16:20 收盘后；11-03 21:42 已手工采到 335 个定义、19,247 条成员、318 个资金流板块，作为当日扫描输入。
- 运行中的调度器日志：`/tmp/opencode/funnel_scheduler_bars3.log`。


## 11-04 收盘后自动核验

当前 2026-11-04 00:32，11-04 尚未收盘，不能提前生成 11-04 行情或板块数据。

- 调度器：PID `2926`，5 个 cron；16:10 日线（仅当天）、16:20 板块/资金流、16:25 基准、16:30 财务、16:45 `funnel_bars`。
- 自动核验器：`run/verify_scheduled_day.py --date 2026-11-04 --wait`，PID `2999`（2026-11-04 14:16 以 setsid 重新拉起），日志 `/tmp/opencode/verify_2026-11-04_running.log`，状态文件 `samples/funnel/scheduled-verification-2026-11-04.status.json`。
- 核验器在 16:55 前只等待，不会提前跑扫描；16:55 后检查 daily_bar_task、board_data_run、board_flow_run、funnel_bar_snapshot、benchmark、financial_run、stock_day 样本，全部就绪后才用 11-04 新快照重跑 Mongo 扫描。
- 预检当前正确返回 `ready=false`，缺失项为 11-04 尚未发生的全部任务；未伪造任何 11-04 数据。


## 漏斗 UI 四层 live 输入与端口

- 新增 `QUANTAXIS/QAStrategy/funnel/live_inputs.py`：`MongoLiveFunnelInputs.defaults/preflight/load`。
- `defaults()` 读最新 `funnel_bar_snapshots`，返回 `as_of=2026-11-03`、`target=2026-11-04`。
- `preflight('2026-11-03')` 返回 `ready=true`，组件：funnel_bar_snapshot、funnel_qfq_bars、funnel_raw_bars、funnel_board_membership、funnel_benchmark、funnel_financial_reports、board_flow_snapshot、xgb_model_runtime 全部 stored/available。
- `load()` 用 `universe_limit=60` 真实验证：58 只、200 根 QFQ、真实板块资金/财务，18.1 秒；不连接 PG。
- 服务端口：
  - `18089` 后端 API / 采集 / 调度：200
  - `18091` 漏斗 UI：200
  - `18092` VPA UI：200
  - `19091` 统一导航：200，`/strategies/funnel`、`/strategies/vpa` 代理均 200
- 真实 UI 扫描：`run_id=5b7e85ecc9bb4416b2defaf344abd3bd`，preflight `ready`，**5,048 候选 / 40 watch / 5,008 skip**，`status=partial`、`errors=[]`、`universe_version=mongo:2026-11-03:top_amount:6000`，`finished_at=2026-11-04T06:43:11Z`。结果写入 `funnel_scan_runs`/`funnel_scan_candidates`。
- 测试：`Ran 310 tests ... OK (skipped=2)`。
