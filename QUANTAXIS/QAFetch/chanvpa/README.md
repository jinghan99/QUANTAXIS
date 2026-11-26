# QAFetch/chanvpa — 只读行情输入

## 职责

复用 VPA 的严格证据入口读取行情，产出带证据的 `ChanVpaInput`。

关键点：**不重新实现取数与校验**。ChanVPA 需要 RAW/QFQ 逐日对齐、交易日历全覆盖、
证券身份、单位声明、除权版本与来源可得时间；这些已由
`QUANTAXIS.QAFetch.vpa.inputs.MongoVPAInputs` 提供。缠论自带的 `DailyBarLoader`
允许原始价且不校验日历覆盖，直接复用会绕过上述证据。

不做：复权变换、`prepare_bars` 校验、结构计算、评分、写库。

## 组件与入口

| 入口 | 作用 |
| --- | --- |
| `ChanVpaInputSource(database, maximum_bars=2000, calendar=None)` | 只读输入源 |
| `source.load(security_id, start_date, end_date, snapshot_id=None)` | 返回 `ChanVpaInput` |
| `ChanVpaInput` | `security_id / name / stock / calendar / meta` |

`meta` 只保留可追溯字段：`snapshot_id`、`snapshot_kind`、`effective_start/end`、
`coverage`、`coverage_verified`、`missing_raw`、`unexpected_dates`、
`volume_comparability_events`、`stored_anchor`、`available_at`、`latest_raw`、
`source`、`raw_content_hash`、`stored_raw_version`、`snapshot_coverage`。

## 执行逻辑

1. 构造 `MongoVPAInputs`（复用项目交易日历 `MongoTradingCalendar`）；
2. `load()` 选择覆盖窗口最大的 QFQ 快照（canonical 优先）；
3. 原样返回 `stock` 与 `calendar`，不做任何降级；
4. 证据缺口由底层抛 `InputUnavailable` / `CalendarUnavailable`，由调用方落状态。

## 副作用

只读 MongoDB（`stock_day`、`stock_day_qfq`、`stock_day_qfq_canonical`、`stock_xdxr`、
`market_data_tasks`、`stock_list`、`trading_calendar_*`）。不建索引、不写集合。

## 验证

由 `doc/chanvpa/cases/preflight_series.py` 端到端覆盖（10 只真实证券，只读）。
2026-11-17 结果：`completed=8`、`unavailable=2`、`failed=0`，不可用原因均为
`volume_comparable`，未出现静默回退。

## 已知限制

- 只支持日线；60 分钟另有 VPA 的 `load_intraday` 契约，本策略未接入。
- 停牌造成的日历缺口会让整只证券 `unavailable`（VPA 既有口径）。
