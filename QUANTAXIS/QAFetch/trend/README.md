# QAFetch / Trend

## 职责

只读获取趋势榜所需的行情与基础数据：canonical 前复权日线、证券清单、交易日历、快照元数据和日线任务回执。

入口：`TrendBarReader`（`reader.py`）。

- `latest_as_of()`：从 `stock_day_qfq_canonical` 选出覆盖 ≥90% 证券的最新日期。
- `stock_list()` / `canonical_metadata()`：证券身份、名称、首尾日期、状态。
- `calendar()` / `latest_closed_day()`：项目交易日历。
- `collection_ready()`：最近全市场日线增量任务是否终态且覆盖最新交易日；任务非成功终态时允许用 `stock_day` 覆盖 ≥90% 作为回退，并记录 `fallback`。
- `load_bars()`：按市场分块，使用 `$in` 批量读取 `stock_day_qfq`，多线程读取后合并。
- `latest_data_date()`：`stock_day` 最新日期，供页面判断 `stale`。

## 数据契约

- 集合：`stock_day_qfq`（`snapshot_id=dev-qfq-canonical`）、`stock_day_qfq_canonical`、`stock_list`、`trading_calendar_days`、`market_data_tasks`、`stock_day`。
- 证券身份：`SH:600000` / `SZ:000001` / `BJ:920001`。
- 价格 CNY，成交额 CNY，成交量 100 股手；不做来源替换。
- 查询必须带 `snapshot_id + market + code + date`，否则会退化为全表扫描。
- 不使用 RAW 替代缺失的 QFQ 快照。

## 执行与异常

- 缺少 canonical、覆盖不足、任务未终态时抛出/返回明确不可用或 `skipped`，不补数据。
- `load_bars` 不修改任何文档；所有查询带 `maxTimeMS`。
- 导入不创建索引、不启动线程、不连接新数据库。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
  tests.QAStrategy.trend.test_service -v
```

真实读取核验在 `run/run_trend_ranking.py --dry-run` 中完成。
