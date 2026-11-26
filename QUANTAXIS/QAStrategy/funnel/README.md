# 漏斗扫描策略：执行与验证

## 目标与阶段

将千股千策四层漏斗适配为 QUANTAXIS 开发环境的研究型选股。计算核心、模型组件、真实数据扫描、回测和交易准入分别验证。当前完整输入加载尚未完成，不能把模型概率或预检页称为完整选股结果。

## 跨模块组件索引

| 职责 | 子包与说明 | 入口 |
| --- | --- | --- |
| 输入与模型读取、就绪 | [QAFetch/funnel](../../QAFetch/funnel/README.md) | `MongoFunnelInputs`、`ModelArtifactSource` |
| RAW/QFQ 规范化 | [QAData/funnel](../../QAData/funnel/README.md) | `canonical_qfq_window` |
| 指标与五特征 | [QAIndicator/funnel](../../QAIndicator/funnel/README.md) | `indicators`、`features.feature_frame` |
| 策略规则与编排 | 本包 | `FunnelScanner`、`FrozenXgbModel`、`FunnelTaskManager` |
| 研究记录保存 | [QASU/funnel](../../QASU/funnel/README.md) | `ScanRepository` |
| HTTP 与页面 | [QAWebServer/funnel](../../QAWebServer/funnel/README.md) | `funnel_routes` |

正式应用内使用 `QUANTAXIS.<模块>.funnel` 路径。独立 dev 入口通过 [明确包装配](../../../run/_funnel_packages.py) 加载上述真实子包并注入依赖，避免同名包覆盖及父包隐式初始化；不创建伪造的 QUANTAXIS 父模块。

## 执行逻辑

1. 明确 run_id、dev/research、股票池版本、行情截止日、带时区决策时间和 Decimal 研究预算。
2. 获取侧预检存储、数据/工件、日期、版本和缺口；不在策略任务函数中实现模型文件或数据源就绪检查。
3. 策略接收显式输入：RAW 可交易状态、锚定截止日的 QFQ、交易日历、PIT 板块/财务、版本绑定的真实模型结果和特殊策略适用性。
4. 验证证券身份、日期集合、可得时间、单位、OHLC、复权锚点与模型时间边界。缺项返回 unavailable/unsupported，不补业务默认分。
5. 计算宏观、板块、基本面、趋势/回归双轨技术评分；结合风险权重、画像、流动性、概率融合、特殊策略、层门槛、相关性和容量限制生成 buy/watch/skip 及逐层原因。
6. 保存层保存研究运行和候选并读回；接口层映射状态、显示进度与原因。取消后未完成结果不准入。

### 运行生命周期

状态只能由运行方显式写入，因此任务管理器另设存活与恢复边界：

- 提交时写入 `instance_id` 与 `heartbeat_at`；看门狗线程每 15 秒续约存活时间，超过 `stale_seconds`（默认 180 秒）无心跳的非终态 dev 运行由 `expire_stale` 标为 failed/StaleRun，并释放 active_key。
- 隐性异常：超过 `max_run_seconds`（默认 7200 秒）的运行会请求取消，由评分循环或加载检查点收尾。看门狗不再排除本进程实例：worker 因 Mongo 终态写入失败而消失时，心跳停止 180 秒后仍会被本进程回收并释放 active_key。
- 启动恢复：后端挂载时把上一进程遗留的非终态运行标为 failed/StaleRun，避免 active_key 永久占用和页面永久“运行中”。
- 取消：本进程内仍在执行的运行只写 `cancel_requested`，在评分或加载检查点生效；不属于本进程的运行（如进程重启后残留）立即 `finalize` 为 cancelled。
- 输入加载阶段通过节流回调检查取消，最长约 2 秒响应一次，不再等待全部四层加载结束。

### 板块分类与宏观/周期语义

行情板块快照同时包含 `industry` 与 `concept` 两类。资金流板块仍按强度选择，但宏观分与周期阶段只使用 **industry 板块**，概念板块（专精特新、QFII重仓、半导体概念等）不得授予周期加分。

- 显式映射表：`sector_taxonomy.py:INDUSTRY_TO_CYCLE`，把证监会/Sina 行业名映射到参数中的 15 个周期板块名；新增行业必须走评审后的映射，不能默认得分。
- 多行业板块：选择成员数最少的已映射行业（最具体），成员数相同按 board_id 稳定排序。
- 周期阶段：按映射后行业的当日涨跌均值计算各阶段得分，取最高者；没有任何映射观测时返回 unavailable，不再因全零平票默认 `early_cycle`。
- 候选 `details` 保留 `industry`、`cycle_sector`、`market_phase`，用于核对宏观 80/40 的来源。

### 前向跟踪回测（方案 A）

不重造历史 PIT 数据，直接跟踪每日真实扫描的 buy/watch 信号：

- 入场：信号创建后的下一个交易日开盘（创建在 09:30 前可用当日开盘；否则下一交易日），遵守 A 股 T+1；
- 出场：入场后第 N 个交易日收盘（N=1/3/5/10/20，1 日也不是当日买卖）；
- 价格：`stock_day_qfq` 的 `dev-qfq-canonical` 计算收益，`stock_day` 校验停牌/涨停入场；
- 成本：默认 15bp 往返，可配置；
- 基准：`tencent:sh_comp` 收盘，计算超额胜率（基准只有收盘价，按入场日/出场日收盘对齐，属近似）；
- 未成熟、停牌、涨停入场、无出场行情分别标记，不按 0 收益计入。

运行：

```bash
python run/run_funnel_backtest.py --dry-run
python run/run_funnel_backtest.py --horizons 1,3,5,10,20 --signals buy,watch
```

默认每个 `as_of_date` 只取候选数 ≥1000 的最新完整运行，避免烟雾/重复运行放大样本；`--all-runs` 可关闭。结果幂等写入 `funnel_backtest_trades` / `funnel_backtest_runs`，每日 19:30 任务自动刷新已成熟信号。

### 2026-11-09 运行卡住修复

18:33 远端 Mongo 超时导致 `fc048431...` 失败后的终态写入也失败，运行停在 `running` 且占用 `active_key`；旧看门狗排除本进程实例，无法回收。已改为：看门狗不排除自身实例，心跳停止 180 秒后回收并释放 active_key；`pending/running` 运行的 PIT 审计返回 `status=pending`，不再误报“无模型版本/烟雾扫描”。重启后该运行恢复为 `failed/StaleRun`，随后 11-09 扫描正常完成：`partial`，`buy=8 watch=40 skip=4715`，PIT `ready=true`，前向统计 240 条 pending。

### 严格 PIT 审计

`QAFetch/funnel/pit.py` 对每个运行逐项校验：行情快照、真实板块成员、真实板块资金流（proxy=0）、PIT 财务、基准、交易日历、QFQ、模型训练截止/可用日、运行范围与参数血统。任一缺失即 `ready=false`，不得进入严格 PIT 统计。

```bash
python run/audit_funnel_pit.py --run-id <run_id>
python run/audit_funnel_pit.py --recent-days 10 --output /tmp/pit.json
```

回测默认启用严格 PIT（`--allow-unverified` 才关闭）；通过审计的 trade 标记 `data_mode=pit`，未通过运行写入 `funnel_pit_audits` 并在回测中跳过。`pending`/`running` 的运行返回 `status=pending`（“扫描仍在进行，PIT 审计待完成”），不会误报“无模型版本/烟雾扫描”；`failed`/`cancelled` 运行返回 `unavailable`。2026-11-09 审计：11-03/04/05/06 四个完整运行全部 ready；11-02 因无快照/成员不可用；两个烟雾运行因候选数 <1000 被拒。

2026-11-09 初始回填（4 个完整运行，990 行）：

| 信号 | 周期 | 样本 | 胜率 | 平均净收益 | 中位 | 超额胜率 | 盈亏比 |
|---|---|---|---|---|---|---|---|
| 观察 | 1 日 | 39 | 84.6% | +1.84% | +1.50% | 94.9% | 9.24 |
| 买入 | 1 日 | 0 | 待成熟 | - | - | - | - |

买入信号因创建时间在 11-05/11-06 收盘后，1 日出场落在 11-09 之后，尚无成熟样本；`pending=946`、`limit_up_entry=5`。该样本只有 11-03 一个观察 cohort，不能作为策略有效证据。

参数来自 `parameters_v1.json`，来源版本为 `funnel_params_dual_momentum_flow_v3`；P0-A 已将运行时快照切换为源 `backend/src/config/funnel_params.json` 值，参数版本为 `qa_funnel_source_parity_v1`，当前差异为 0。源快照见 [parameters_source_v1.json](parameters_source_v1.json)，逐项差异见 [parameter_diff_v1.json](parameter_diff_v1.json)，决策与阶段见 [REQUIREMENTS_DIAGNOSIS.md](REQUIREMENTS_DIAGNOSIS.md)。默认规则参数不代表可填充缺失市场输入。

## 模型语义

工件版本 `xgb_20260901_2128_8c27a955`，读取和校验由获取侧负责。五特征采用源 compute_all_factors 公式及一根已观察 bar 的移位，不采用同名轻量函数的简化 ADX/20 日量比。推理遵循 early stopping 的 best_iteration 范围。

源标签期限为十交易 bar，概率不是明日收益概率。校准是明确保存的源默认 Platt 变换，未经过本批经验校准或样本外准入验证。工件时间元信息只有可证明的训练结束上界与可得日期，精确训练/验证切分日期未持久化；据此保守验证并保持 research_only。

## 时间、价格与副作用

特征仅使用决策时可得的完整 bar；财报可得时间与报告期分离；不以当前成员代替历史成员。技术输入为 QFQ，可交易价格/预算约束为 RAW。复权买入/止损/目标规划不可直接成交。

本包不连接数据库、不采集、不训练、不初始化账户、不下单。任务编排调用注入的读取/保存能力会产生已声明的研究记录；构造线程池和关闭管理器也有生命周期成本。生产交易准入始终为 false。

## 源快照研究扫描（P1）

为打通真实四层输入，新增独立的源 PostgreSQL 研究快照适配：

- `QUANTAXIS/QAFetch/funnel/source_pg.py`：只读读取源库的 RAW/QFQ、板块成员/评分、指数、财务报告；不写库、不启动服务。
- `QUANTAXIS/QAStrategy/funnel/source_pg_adapter.py`：把源快照转换为显式 `RunContext`/`MarketInput`/`StockInput`，调用冻结 XGB 工件推理。
- `QUANTAXIS/QAStrategy/funnel/result_quality.py`：保存前检查候选唯一性、信号枚举、分数有限性与 0–100 范围、证据时间边界。
- `run/start_funnel_scan.py`：研究 CLI，输出 `samples/funnel/<run_id>/result.json` 与 `summary.md`。

首次真实扫描（2026-10-30，研究、非生产）：

```bash
QA_SOURCE_PG_DSN='<source-pg-dsn>' \
  python run/start_funnel_scan.py --as-of 2026-10-30 --limit 500 \
    --board-flow-mode member_aggregate
```

结果：`loaded=490`，`buy=0`，`watch=18`，`skip=472`，状态 `partial`。证据见
`samples/funnel/funnel-source-pg-2026-10-30-20261102221954/`。`buy=0` 表示当日没有股票同时通过买入分数、层门、板块门和流动性门，不代表扫描失败；可交付股票为 18 个 watch 候选。

11-02 研究扫描（成员快照 10-30，板块评分由 11-02 成员 `amount_change` 推导，使用全市场 30% 分位流动性下限 1.5 亿）：

- 493 个候选，`buy=0`，`watch=40`，状态 `partial`。
- 证据：`samples/funnel/funnel-source-pg-2026-11-02-20261102225952/`。
- 与源 11-02 扫描（4,851 只，4 个 watch）尚未 parity；差异与根因见同目录 `parity.md`。主要原因是股票池/流动性下限、板块评分来源、XGB 快照版本和 688766 QFQ 异常。

### MongoDB 正式输入快照

已实现隔离的 MongoDB 输入快照路径：

```bash
# 写入：源 PG 快照 -> 显式契约 -> Mongo 快照
python run/write_funnel_input_snapshot.py --as-of 2026-11-02 --limit 500 \
  --include SH:688766,SZ:002961,SZ:300400,SZ:301571 \
  --board-flow-mode member_aggregate \
  --snapshot-id funnel-input-2026-11-02-parity-v1 --replace

# 读取：只读 Mongo 快照 -> 扫描
python run/start_funnel_mongo_scan.py --snapshot-id funnel-input-2026-11-02-parity-v1
```

- 集合：`funnel_input_snapshots`（元数据/市场层）与 `funnel_input_stocks`（逐证券契约，含 200 根 QFQ bar）。
- 快照 ID：`funnel-input-2026-11-02-parity-v1`，493 只证券。
- 结果：`samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v1/result.json`。
- 与同一输入的源 PG 扫描逐项比较：493 个 `security_id` 全部一致，`signal/scores/reasons` **0 差异**。
- 该路径不读取或覆盖共享 `stock_day`/`stock_day_qfq`，是研究快照，不是生产行情链路。
- HTTP 验证：独立 18095 服务 `preflight=ready`，提交 run `5e9ce387551f483fa705071e6c29622f`，终态 `partial`，`processed=493/493`，候选端点返回同一批候选；验证后停止 18095，未影响 18089/18091。
- 源窗口 parity 尝试 v2：`funnel-input-2026-11-02-parity-v2`，`technical_window=100`、`technical_minimum_bars=30`、`volume_ratio_mode=neutral`、全市场流动性下限 1.5 亿；002961/300400/301571 已进入评分，但画像为 reversion 且触发 `profile_limit`，源为 mixed。当前 parity 被源缓存画像/技术快照阻塞，详见 `samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v2/parity.md`。
- parity v3：使用源 scan 561 实际参数 `parameters_source_scan_561.json`、100 根技术窗口、`profile_mode=neutral`；002961/300400/301571 的 technical 分与源**完全一致**（73.1/64.1/58.4）。仍因 sector 57-60 vs 源 83-93、fundamental 61-73 vs 源 55-60 和容量排序不同，最终 watch 集合未 parity；688766 仍 quarantine。详见 `samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v3/parity.md`。
- 全市场 11-02 扫描：`samples/funnel/funnel-source-pg-2026-11-02-20261103075148/`，4,807 个候选、0 buy / 4 watch / 4,803 skip，质量检查 ok。watch 数量与源策略同为 4，但集合不同；002961/300400/301571 的技术分 73.1/64.1/58.4 与 fundamental 55.0 均与源一致，均因 `capacity:profile_limit:mixed` 淘汰；688766 仍 QFQ quarantine。剩余最大差异是 sector 57-60 vs 源 83-93。详见该目录 `parity.md`。
- parity v4：`funnel-input-2026-11-02-parity-v4` 使用 `fundamental_mode=source_missing` 复现源扫描缺失财务指标的状态；002961 已成 watch，300400/301571 的 technical（64.1/58.4）和 fundamental（55.0）均与源一致，但仍因 `capacity:profile_limit:mixed` 被淘汰；688766 仍 QFQ quarantine。证据：`samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v4/result.json`。

数据口径与限制：

- 板块资金是成员 K 线 `amount × return` 的研究聚合，不是交易所主力资金真值。
- 北向、股息率、换手率、流通市值当前无源快照，填 `0.0`；它们不参与当前基本面评分公式。
- PE 由已公告报告的 TTM EPS 与 RAW 收盘价计算，PB 由报告 BPS 计算。
- 没有 11-02 的板块成员/评分快照；本次扫描截止 2026-10-30。11-02 及之后需要补齐当日板块/成员快照后重跑。
- 该结果不构成生产准入、回测收益或交易信号。

### 板块资金采集与 `SectorInput`

新增显式板块资金链路，默认不再把成员 K 线聚合冒充真实板块资金：

- `QUANTAXIS/QAFetch/funnel/board_flow.py`：显式 `sina` / `eastmoney` 源适配；不写库、不自动换源。当前网络下 EastMoney 不可达，Sina 端点可用。
- `QUANTAXIS/QASU/funnel/board_flow.py`：原始行、规范化资金流、采集回执写入 MongoDB；按 `(source, as_of_date, board_type, board_name, ...)` 幂等 upsert，同日重采会把上一回执标为 `superseded`。
- `QUANTAXIS/QAFetch/funnel/board_flow_snapshot.py`：只读、来源显式、校验 `is_proxy=false`、因子版本和评分一致性。
- `run/collect_board_flow.py`：采集 CLI。

```bash
# 显式选择 Sina；行业 + 概念
python run/collect_board_flow.py --source sina --board-types industry,concept --limit 100

# 漏斗消费真实板块资金；未匹配板块逐只显式 unavailable，不回退成员聚合
QA_SOURCE_PG_DSN='<source-pg-dsn>' \
  python run/start_funnel_scan.py --as-of 2026-11-03 --limit 5000 \
    --board-flow-mode snapshot --board-flow-source sina \
    --technical-window 100 --technical-minimum-bars 30 \
    --profile-mode neutral --volume-ratio-mode neutral \
    --fundamental-mode source_missing
```

- 集合：`board_flow_runs`、`board_source_snapshots`、`board_flow_snapshots`。
- 板块分公式：`50 + clamp(real_main_flow / 1e8 * 2.5, -25, 25)`；`real_main_flow` 为源净流入金额，`is_proxy=false`。
- 快照必须与扫描 `as_of_date` 同日；默认拒绝收盘前采集的盘中快照，需显式 `--allow-intraday-board-flow` 才接受。
- 源板块名与 Sina 板块名仅做精确匹配，不做模糊映射；未匹配板块的证券会以 `board flow snapshot unavailable for board ...` 跳过。当前 11-03 Sina 快照 194 个板块，与源板块名精确交集约 18 个，覆盖率是后续需要补齐的映射/采集口径问题。
- Sina 不返回权威交易日，`trade_date=null`、`trade_date_source=not_reported`、`source_quality=partial`；`as_of_date` 来自实际采集时间，不用接口“今日”伪造历史。
- 11-02 的板块资金不能用“今日”接口回补；11-03 盘中已采到 194 个板块，收盘后需重采同一日期快照再跑端到端扫描。

## Mongo 原生数据层

漏斗数据采集已从 PG 只读快照扩展为独立的 MongoDB 数据层：

- `funnel_bars`：按 `(snapshot_id, security_id, date, adjustment)` 保存 RAW/QFQ 260 根窗口；写入由 `QASU/funnel/bar_collection.py` 负责，不覆盖共享 `stock_day`/`stock_day_qfq`。
- `funnel_bar_snapshots`：快照元数据（`as_of_date`、首末日期、证券数、失败数、状态）。
- `funnel_board_definitions` / `funnel_board_memberships`：Sina 板块定义与当前成员。
- `funnel_benchmark_klines`：`tencent:sh_comp` 日线基准。
- `funnel_financial_reports`：TDX 财务报告，含 `publish_date_estimate` 和 `regulatory_deadline_estimate` 标记。
- `board_flow_snapshots`：真实板块资金流。

采集命令：

```bash
# 当前 TDX universe，2025-09-01..当前交易日，8 个并发 worker
python run/collect_funnel_bars.py --start-date 2025-09-01 --end-date 2026-11-03 --workers 8

# 板块定义/成员/资金流（同一 Sina 分类，名称可直接 JOIN）
python run/collect_board_data.py --source sina --board-types industry,concept

# 基准和财务
python run/collect_benchmark.py --benchmark tencent:sh_comp --start 2025-09-01 --end 2026-11-03
python run/collect_financial.py --source tdx --count 8
```

Mongo 原生扫描：

```bash
python run/start_funnel_scan.py --source mongo --as-of 2026-11-03 --limit 6000 \
  --board-flow-mode snapshot --board-flow-source sina \
  --technical-window 0 --technical-minimum-bars 200 \
  --profile-mode computed --volume-ratio-mode kline \
  --fundamental-mode external \
  --decision-time 2026-11-03T23:59:00+08:00
```

- `--source mongo` 只读上述 Mongo 集合；缺数据显式失败，不回退 PG。
- 板块定义/成员来自 Sina，与 `board_flow_snapshots` 使用同一 `category/board_code`，避免模糊名称映射。
- 财务 `publish_date_estimate` 按监管披露截止日推导，不是公告原文；证据中明确标记 `regulatory_deadline_estimate`。
- 默认 `--source pg` 保留历史 parity 路径；Mongo 路径是当前目标。

定时任务由 `QUANTAXIS/QASU/daily_schedule.py` 注册，后端启动时设置 `QA_ENABLE_DAILY_COLLECTION_JOB=1`：

- 16:10 日线增量（TDX universe，仅当天）
- 16:20 板块定义/成员/资金流
- 16:25 Tencent 基准
- 16:30 TDX 财务

### 漏斗 UI 的 MongoDB 四层 live 输入

- `QUANTAXIS/QAStrategy/funnel/live_inputs.py`：UI 侧 `MongoLiveFunnelInputs`，提供 `defaults/preflight/load`。
- `defaults()` 读取最新完成/部分完成的 `funnel_bar_snapshots`，返回 `as_of_date` 与下一自然日 `target_date`；另读取 `trading_calendar_days`（`environment=dev`、`market=SH`）返回 `latest_trade_date`（≤ 今天），供前端“目标观察日期”默认值使用，日历不可用时回退最近工作日。
- `preflight()` 读取 `funnel_bar_snapshots`、`funnel_bars`、板块成员、基准、财务、`board_flow_snapshots`，并检查 XGB 工件；缺任何必需项即 `ready=false`。
- `load()` 组合 `MongoFunnelReader` 与 `SourcePgFunnelInputs` 的纯策略编排（仅类名沿用），真实读取 Mongo 四层数据，不连接 PG，不回退冻结快照/成员聚合。
- 真实 11-03 验证：`preflight=ready`；`universe_limit=60` 时成功构建 58 只、200 根 QFQ、真实板块资金与财务，耗时约 18 秒。

启动 UI：

```bash
# 开发环境：18089 主后端已通过 mount_strategies 挂载漏斗
python run/start_backend.py --port 18089 --enable-collection
```

页面：

- `/strategies/funnel/`：扫描列表页，发起扫描、预检、扫描记录、最新候选预览。
- `/strategies/funnel/runs/{run_id}`：详情结果页，候选筛选/排序/分页、候选详情抽屉、运行日志流。
- 日志写入 `funnel_scan_logs`，通过 `/api/runs/{id}/logs` 增量读取，`/api/runs/{id}/logs/stream` 提供 SSE。

VPA UI：与漏斗相同，由 18089 的 `mount_strategies` 挂载，不再提供独立页面或端口。

统一导航：`http://127.0.0.1:19091/`，左侧选择“漏斗选股”和“VPA 量价研究”。

### XGBoost 训练与模型版本

- `QUANTAXIS/QAFetch/funnel/training_source.py`：只读 `funnel_bars` QFQ 日线，按快照/日期分批加载，不连接 PostgreSQL。
- `QUANTAXIS/QAStrategy/funnel/trainer.py`：五特征、10 日/1% 标签、按交易日切分；训练/验证/测试之间设置 gap 和标签 purge，记录精确窗口。
- `QUANTAXIS/QASU/funnel/model_registry.py`：Mongo `funnel_model_versions`、`funnel_training_runs`、`funnel_model_activations`；单 active 版本 + 训练单活。
- `run/train_funnel_model.py`：CLI 训练、生成 manifest/artifact、注册并可选激活。
- API：`GET /api/models`、`POST /api/models/{version}/activate`、`POST /api/models/reload`、`POST /api/models/train`、`GET /api/training`。

全市场训练（2026-11-04，训练截止 11-03）：

- 947,255 train / 162,691 valid / 108,353 test 行。
- 时间窗口：train 2025-10-09..2026-07-06，valid 2026-07-21..2026-08-31，test 2026-09-15..2026-11-03。
- test AUC 0.4757、RankIC -0.1036；模型可用但**没有正 OOS 证据**，页面和注册表如实展示，不宣称有效或生产准入。
- 源训练按股票块切分且验证集复用，已在本实现中改为时间切分；旧模型仍保留用于历史运行复现。

## 验证逻辑与命令

在仓库根目录使用 Windows quantaxis Python 3.11：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QAStrategy/funnel -t . -p "test_*.py"
```

覆盖正常、异常、空输入、重复身份、错误单位、未来/过期证据、缺因子、取消、预算、涨跌停、相关性、确定性、工件哈希和真实原生推理。源公式对照仅静态抽取纯函数，不导入源业务应用。构造数据只证明契约，不能证明真实行情覆盖或策略收益。

单证券真实验证须从 MongoDB 的完成回执选取完整 RAW/QFQ 窗口，核对内容/窗口版本和单位后输出特征日期、工件哈希及原始概率；这仍不证明交易日历或全市场/完整漏斗可用。完整扫描验收还必须具备全部真实输入、候选/淘汰证据和持久化读回。

## 验证状态

- 目录调整前：32 项核心/HTTP/任务测试与 16 项启动回归通过；历史浏览器运行 `c05ec514f1d742149d38d511fbfcc9f0` 因输入不足处于 unavailable。
- 本次迁移后：48 项漏斗测试及 16 项启动回归通过（合计 64）；取消保存路径的终态遗漏已按确认补齐。
- 真实只读输入：SH:600000，2020-01-02 至 2026-10-30 共 1,653 根，RAW/QFQ 内容及窗口哈希、锚点和声明单位校验通过；特征日期 2026-10-29。
- 原生推理与源 XGBClassifier 的 early stopping 范围对照通过；原始概率 0.5034751296043396，源默认变换后 0.479356，仅为十 bar 标签的研究组件输出。
- 18091 已重启并经真实 Chrome 点击扫描；运行 50b0845011d440359b43385cefb2e2c3 因覆盖统计 COLLSCAN/15 秒超时失败，候选记录 0，活动键已释放。原失败展示问题已在 2026-11-02 收尾批次修复；旧运行及超时原文继续保留。
- 原采集任务读回为 failed（1852/5225，11 项失败），本批未重跑或修改行情；计数为当前验证时点，不能作为实时数据。
- 完整上游套件的应用导入有索引副作用，本批未运行；PyCharm/WSL/生产均未验收。原文错误、哈希及前轮记录保存在 source_manifest.json。
- 未完成：完整四层 MongoDB 输入加载、板块/财务/日历及特殊因子适配、完整真实评分扫描、样本外/回测/交易准入。

## 2026-11-09 板块映射与宏观修复验证

- 运行 `f165bd80f5014c87ad9813aca0bb19a2`（as_of=2026-11-06，4,762 只，partial，2 只输入不可用）：周期阶段为 `recession`，655 只评分中 142 只宏观 80 分（映射到医药生物/食品饮料/交通运输/银行/公用事业），513 只为其它行业或阶段外行业保持 40 分；`buy=7`、`watch=40`。
- 7 只买入全部为映射后的周期行业：医药生物 3、食品饮料 2、交通运输 2；候选 `details` 同时保留资金流板块 `sector`、`industry`、`cycle_sector` 和 `market_phase`。例如 SH:600018 的资金流板块是概念“QFII重仓”，行业为“水上运输业”，周期为“交通运输”。
- 修复前同一 as_of 的 `b470372f...` 为 `buy=0`、宏观全部 40、阶段固定 `early_cycle`；本次对照证明映射与阶段计算生效，而不是调低买入阈值。
- 真实耗时：输入加载 15:41:39→16:08:08（约 26.5 分钟，远程 Mongo 逐证券查询），评分约 1 分钟；每日 17:00 起的定时任务按 30 分钟重试，加载慢不会跳过当日扫描。
- 测试：`test_sector_taxonomy`、`test_snapshot_serialization` 等 38 项通过；全量可运行漏斗测试 71 项通过（3 个模块仍因上游导入索引副作用无法在本机运行）。

## 2026-11-08 运行生命周期修复验证

- 根因：运行终态只能由执行它的进程内线程写入；进程退出/重启后没有恢复或超时机制，运行长期停在 running，且 `active_key` 一直占用，取消也只写标记而无人收尾。
- 修复：提交写入 `instance_id`/`heartbeat_at`；看门狗每 15 秒续约并按心跳判僵死；启动时恢复上一进程遗留运行；取消在无本地 worker 时立即落终态；加载阶段加入节流取消检查点；超过最大时长请求取消。
- 单元/契约测试：`tests.QAWebServer.funnel.test_api`、`tests.QASU.funnel.test_repository` 共 18 项通过；新增取消残留立即终态、上一进程运行恢复、远程心跳只请求取消、心跳只刷新存活、finalize/expire_stale 释放活动键。
- 真实数据读回：残留运行 `8ad54855de3d4777b000f00794ccd213` 由 2026-11-08 20:43 启动的后端恢复为 `failed/StaleRun`，`finished_at=2026-11-08T12:43:49Z`，`active_key` 已释放；原 `processed=225/5051` 与 15 条日志保留。
- 真实提交/取消：`79a532d9f6184f2984174c9aa101c53a` 提交返回 202；四层加载阶段取消约 8 秒后落 `cancelled`（`error=cancelled before the live input load completed`），未产生候选，活动键释放。
- 限制：社区前端是编译产物，没有可编译源码；恢复后的状态显示为现有 `failed` 映射，未新增“异常关闭”独立文案。本批未重跑 5,051 只完整扫描。`test_live_inputs`/`test_source_pg_adapter` 在导入时触发上游 QUANTAXIS 初始化（QIFI 在 127.0.0.1:27017 建索引）而无法在本机无本地 Mongo 的环境运行，属既有副作用，本次未修改。

## 2026-11-02 收尾验证

- 获取侧预检保留 15 秒查询超时，移除当前无业务意义的全市场 RAW/QFQ 覆盖聚合。完整输入 load 尚未实现，四项覆盖统计返回 JSON null，并显示未测得原因；集合存储条数不能代替覆盖完整性。
- 页面把 failed/cancelled/unavailable/unsupported 与 completed/partial 分开；未完成运行的候选数显示 `-`，已有中间记录仅供排查。正常完成且确实没有通过候选时显示 0；partial 单独提示部分完成。
- 本工作区 56 项漏斗测试与 16 项既有启动回归通过（72 项合计）。页面状态函数在已有 Node 中执行正常、部分、失败、取消、缺输入及未知状态契约，无新增 Node 依赖。
- 实际 Chrome 点击运行 `f2e3f3cd36bf4ee0aa11800900ee4ea5`：行情截至 2026-10-30、观察日期 2026-11-02、研究预算 100000 元；终态 unavailable/blocked、候选文档 0、business_success=false、活动键已释放。预检 HTTP 一次实测 0.0397 秒，模型工件组件 available。该耗时不是性能上限承诺。
- 历史失败运行 50b08450 的页面已核验：保留原始错误，候选数 `-`，显示未产生有效结论。取消展示由构造契约测试覆盖，本批未创建真实取消运行。
- 本批仅重启独立 18091 并保存研究运行，未启停 18089、重跑采集、修改行情、下单或部署。
- QAUtil 原有 2026 日历误含 02-23、05-04、05-05 三个休市日，已按[上交所公告](https://www.sse.com.cn/disclosure/announcement/general/c/c_20251222_10802507.shtml)只读登记；此批未改日历。板块、指数、财务及日历/状态等完整适配与全市场评分仍未完成。

### 当前代码的漏斗测试命令

在仓库根目录使用 Windows quantaxis 环境。以下只加载漏斗测试，不导入上游应用初始化；临时测试数据不证明真实业务成功。源项目纯函数对照在相邻 `thousand-stock-strategies` 存在时执行，否则明确 skip。真实模型工件及 XGBoost 3.2.0 为必需依赖；页面状态函数使用已有 Node，未安装时明确 skip。

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest tests.QAStrategy.funnel.test_contract tests.QAStrategy.funnel.test_parameters tests.QAStrategy.funnel.test_scoring tests.QAStrategy.funnel.test_model tests.QAFetch.funnel.test_model_source tests.QAFetch.funnel.test_inputs tests.QAData.funnel.test_normalize tests.QAIndicator.funnel.test_features tests.QASU.funnel.test_repository tests.QAWebServer.funnel.test_api
```

实际验证使用 `-I -S -B`，显式添加 quantaxis/site-packages 和仓库根目录后通过 unittest.loadTestsFromNames 加载同一组模块。工作区另验证 `tests.test_run_launchers` 共 16 项；该测试及其他 backend/frontend 启动脚本属于既有未提交工作，不包含于拟议的漏斗提交。完整上游回归因应用导入的索引副作用未执行，不能把 72 项称作全项目通过。

另在临时目录仅复制拟提交的 60 个文件，执行同一组漏斗测试：56 项运行、51 项通过、5 项因缺少相邻源项目而明确 skip（原文 `Ran 56 tests in 1.953s; OK (skipped=5)`）。这证明该提交清单的启动装配、包导入、模型资源和测试不依赖工作区其余未提交文件；源公式对照以工作区 72 项无跳过结果为准。临时目录不连接业务库。

### 收尾与提交边界

拟提交六个职责模块的 funnel 子包、相应测试及必要的 tests 包标记；启动只包含 `run/start_funnel.py`、`run/_funnel_packages.py`、已有的 `run/_bootstrap.py` 与 `run/__init__.py`，确保新检出代码不依赖未提交的启动帮助文件。共享帮助文件仅随依赖纳入，本批不改写。

规则文档 AGENTS.md 和仅增加 XGBoost 3.2.0 的 local-dev/requirements.lock 一并列入待审清单。数据库连接仍从用户本机配置读取，不提交 database.json、凭据或运行数据。VPA、采集、部署、社区前端、IDE 配置、其他启动脚本和样本不纳入。状态为开发分支研究组件收尾，完整选股与生产准入仍未完成。

## 信号消息（signals.py）

`signals.py` 读取最近一次 completed/partial 扫描候选，只把 `buy`/`watch`
转成消息（`skip` 不出），带综合得分、最终排名、概率与首条理由。消息不构成
推荐，`production_eligible` 原样保留。测试：`python -m unittest
tests.QAStrategy.signals.test_service -v`（覆盖 `other` 范围与链接）。
