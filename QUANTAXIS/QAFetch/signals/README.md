# 信号投递只读输入（QAFetch/signals）

为消息中心提供已采集数据的只读视图，不做评分、不写库、不补默认值。

## 接口

| 方法 | 返回 | 来源 |
| --- | --- | --- |
| `latest_trade_date()` | `YYYY-MM-DD` | `stock_day` 最大日期（`date_1` 索引） |
| `positions()` | `{security_id: {...}}, notes` | `history`（每账户最新交易日）、`QAREALTIME.account`、`funnel_position_tasks` |
| `watchlist()` | `{security_id: name}` | `chan_watchlist` |
| `last_closes(ids, as_of)` | `{security_id: {date, close}}` | `stock_day` 截至数据日的最近一根 |
| `vpa_scans_for(ids)` | 最新数据日的扫描文档 | `vpa_daily_scans` |
| `vpa_directional(limit)` | 方向性扫描（按关注度截断） | `vpa_daily_scans` |
| `vpa_summary()` | 数据日与偏多/偏空条数 | `vpa_daily_scans` |
| `funnel_latest(max)` | 最近 completed/partial 运行 + 候选 | `funnel_scan_runs`/`funnel_scan_candidates` |
| `funnel_summary()` | 运行数据日与买/观察条数 | 同上 |

## 口径与边界

- 持仓聚合按证券合并账户数量与成本（Decimal 计算后保留 4 位），并附 `plans`
  （模拟盘计划价）；同一证券出现在多个账户时不重复出消息。
- 读取失败不静默：返回 `notes`，由服务层写入来源回执。缺失收盘价明确跳过风控检查。
- 所有查询带 `max_time_ms` 与结果上限；不加载全市场文档，只按证券、数据日或
  已保存的扫描结果查询。
- 证券身份统一为 `SH:600018`；`chan_watchlist` 的无冒号格式在此归一化。

## 验证

由 `tests.QAStrategy.signals.test_service`（假输入）与真实数据 dry-run 覆盖；
本模块没有独立单测，实际字段由 `tests.QASU.signals.test_repository` 的消息文档契约间接校验。
