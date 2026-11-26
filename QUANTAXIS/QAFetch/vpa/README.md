# QAFetch / VPA

## 职责、组件和执行链

只读行情、快照、官方日历及执行证据就绪检查。实际组件/入口：`inputs.py；MongoVPAInputs`。日历读取复用项目级 `QAFetch/trading_calendar.py` 的 `MongoTradingCalendar`；日历只存 MongoDB，不再使用 JSON 快照。

项目级 `QAFetch/trading_calendar_refresh.py` 迁移自千股千策的日历刷新接口（AKShare `tool_trade_date_hist_sina()` + 本地 `trading_days` 表）。分析路径只读 Mongo `trading_calendar_days` / `trading_calendar_snapshots`；只有显式 `run/update_trading_calendar.py --write` 才写 Mongo。写入前会用官方休市区间与迁移交易日表逐年核对，不一致则拒绝写入。

由QAStrategy/vpa明确装配，输入经既定契约进入本包，输出交给下游。[主README](../../QAStrategy/vpa/README.md)索引完整调用链、参数、API与运行命令；[PROGRESS](../../QAStrategy/vpa/PROGRESS.md)记录实际状态、失败及证据。

## 数据、异常和副作用

使用明确市场身份、来源/版本/可得时间；价格/金额CNY，股和百股手显式转换。QFQ用于结构、RAW用于成交估值，量额不复权。历史重建不能称为历史PIT。空数据、缺失、过期、异常或不支持的区间明确报错，不补数据或默认评分；取消与部分完成由策略任务记录，纯计算包不另起任务。

`defaults` / `load` 额外返回只读展示字段：`security_name`、`security_source`（来自 `stock_list`）、`latest_raw`（`stock_day` 最新收盘与涨跌）、`snapshot_latest_date`（所选 QFQ 快照末日期）。`latest_raw` 与快照覆盖独立计算，用于区分“原始行情已采集”和“前复权快照尚未覆盖”。

快照选择沿用 `_choose_snapshot` 的“实际有效覆盖最长优先”规则，并优先当前连续规范快照：`stock_day_qfq_canonical` 中状态为 `completed` 的 `snapshot_id` 若覆盖请求区间，会与任务快照一起比较，覆盖长度相同时优先 canonical。日增量任务仍只写单日 QFQ 快照，但每日采集后的 `QASU/qfq_canonical.py` 会从已存 RAW 重建连续序列，因此图表末日自动跟随最新已收盘交易日。本包不跨快照拼接，也不静默改用 RAW；失败或未建立 canonical 时回退旧任务快照并明确 `snapshot_kind=task`。

`load_intraday` 读取 `stock_min.type='60min'` 的完成 bar，按交易日套用 canonical 日线 `adj`，并显式返回 `timeframe=60min`、`price_basis=daily_qfq_factor_applied`、`volume_unit=shares`、`bar_time`、缺失/不完整交易日。分钟级 `units.vol` 必须是 `shares` 或 `100-share lots`；采集侧对分钟数据统一写 `shares`，不接受把日线“百股手”口径直接套到小时线。

导入不创建账户/索引/任务。获取侧只读；保存侧显式initialize/admit/save会写研究记录；Web显式任务/证据提交才调用保存，预检/图表只读；账户/成交只修改研究实例，不连接网关。启动、初始化和真实写入需要对应授权；本批授权与执行情况见主进度。配置/凭据保留原权威位置，不按策略复制。

日历刷新是显式写入：默认只校验不落盘；`--write` 才写 Mongo 两个集合。2020 年春节使用 2020-01-27 延长休市公告，因此 2020 快照的 `available_at` 晚于年初，严格 PIT 会据此拒绝早期区间，历史重建模式可用。当前已写入 1990-12-19 至 2026-12-31 共 8797 个交易日（SH/SZ）及 2021-11-15 起北交所 1246 个交易日；Ubuntu `/home/jinghan/.venvs/quantaxis` 已安装 `akshare 1.20.27`，真实 AKShare 拉取与每日增量任务已通过。

## 验证逻辑与可执行命令

仓库根目录执行：

```powershell
/home/jinghan/.venvs/quantaxis/bin/python -I -B -S -c "import sys,sysconfig,unittest; from pathlib import Path; sys.path[:0]=[sysconfig.get_path('purelib'),str(Path.cwd()),str(Path.cwd()/'QUANTAXIS/QAStrategy')]; r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.QAFetch.vpa.test_inputs')); sys.exit(not r.wasSuccessful())"
```

对应测试覆盖正常、异常、空数据及边界契约；全链路与真实运行核验见主README。验收须检查本职责输出和下游真实读回/页面，不能用构造样本证明真实行情或收益。

2026-11-05：本包11项通过（含2020–2026官方休市区间、2020春节延长、刷新校验与拒绝写入用例）。VPA 全量89项通过。真实只读分析 SH:600000/SZ:000001 各1653根（2020-01-02–2026-10-30），覆盖完整。刷新命令示例：

```powershell
/home/jinghan/.venvs/quantaxis/bin/python run/update_trading_calendar.py --source-db E:/PycharmProjects/thousand-stock-strategies/backend/data/sqlite/trading_calendar.db --start-year 1990 --end-year 2026 --write
```

完整目标未完成项见PROGRESS；生产部署/实盘/完整项目回归未验证。
