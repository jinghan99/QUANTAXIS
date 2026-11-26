# 缠论行情读取（QAFetch/chan）

只读：日线取 `quantaxis.stock_day`，分钟/小时线取 `quantaxis.stock_min`，
`adjust=qfq` 时取 `quantaxis.stock_day_qfq` 的规范快照；产出 `RawBar` 列表。
不做结构计算、不落库、不写任何集合。

## 数据覆盖（实测 2026-11-13）

| 集合 | 覆盖 | 说明 |
|---|---|---|
| `stock_day` | 2020-01-02 ~ 2026-11-13 | 原始价（`adjustment=raw`） |
| `stock_min` | 按 `type` 区分 1/5/15/30/60 分钟；`60min` 已覆盖 2026-05-18 ~ 2026-11-13 | 单标的按需采集，覆盖随采集任务增长，不预设起点 |
| `stock_day_qfq` | 规范快照 `dev-qfq-canonical` 覆盖 2020-01-02 ~ 2026-11-13（`SH:600000` 实测 1663 行） | 按 `snapshot_id+market+code+date` 索引有界查询；不能无界 `count_documents`（会超时） |
| `stock_day_qfq_canonical` | 5580 个 `completed` 证券元数据 | 提供 `snapshot_id/first_date/last_date/row_count`，用于选择规范快照与标记覆盖 |

> 书中 2007—2016 案例（远望谷、银润投资、佛山照明、葛洲坝等）**当前库无覆盖**，
> 无法回放；真实数据验证改用 2021—2026 行情。

## 执行逻辑

1. 代码前缀推断市场：`6/9→SH`、`0/2/3→SZ`、`4/8→BJ`；
2. 日线查询必须带 `hint(market_1_code_1_date_1)`，否则全表扫描；
3. 结果按 `date` 升序，转换为 `RawBar`（`dt` 为 `datetime`，`idx` 从 0 递增）；
4. `adjust=qfq`：
   - 先从 `stock_day_qfq_canonical` 解析该证券当前 `completed` 快照的 `snapshot_id`；
   - 再按 `snapshot_id+market+code+date` 带 hint 查询 `stock_day_qfq`，日期上界用请求 `end`；
   - 快照未覆盖请求窗口时返回已覆盖部分，并在 `loader.last_source` 标记
     `coverage=partial` 与覆盖区间；找不到规范快照时抛 `DataUnavailable`，不回退 raw；
   - 分钟线没有前复权口径，`freq=60m&adjust=qfq` 显式失败；
5. 分钟/小时线（`load_min`，`hint(market_code_type_datetime)`）：
   - `stock_min.datetime` 是 `YYYY-MM-DD HH:MM` **字符串**，区间上界必须用
     `$lt`「`end` 次日 0 点」，不能写 `$lte: end`（`"2026-11-12 10:30" <= "2026-11-12"`
     为 False，会把 `end` 当天全部 bar 丢掉，表现为采集成功但当天 K 线不显示）；
   - 只返回 `datetime <= now(Asia/Shanghai)` 的 bar，仍在形成的 bar 不参与；
   - 窗口内全是被过滤的未完成 bar 或确实无数据时抛 `DataUnavailable`；
6. W/M 由日线向上聚合，不做向下拆分（qfq 时由 qfq 日线聚合）；
7. 无数据时抛 `DataUnavailable`，不返回空列表。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
    discover -s tests/QAFetch/chan -t . -v
```

测试使用假集合，不连数据库：市场推断、排序、字段解析、空数据异常、
多标的部分成功、`adjust=qfq`（规范快照过滤、partial 覆盖、缺快照显式失败、
分钟线 qfq 不支持），以及 `stock_min` 结束日包含/未完成 bar 排除的回归用例
（`test_load_min_includes_end_day_bars`、`test_load_min_excludes_forming_bar`）。

## 副作用

只读连接；`close()` 释放客户端。无写操作、无索引创建。
