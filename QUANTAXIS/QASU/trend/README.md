# QASU / Trend

## 职责

趋势榜结果的持久化、幂等写入、运行回执和读回。

入口：`TrendScoreRepository`（`repository.py`）。

## 集合

### `trend_daily_scores`

```text
environment, as_of_date, board_kind, pool, security_id,
rank, trend_score, raw_score, ema3_score,
f1, f2, f3, slope_annual, r2, er, ma_score, ma5/10/20/60,
close, amount20, strong, in_strong_list, strong_entry, tags[],
suspended_days, gap_days, one_word_days, run_id, computed_at
```

- `board_kind`：`long_60` / `launch_20`
- `pool`：`main`（剔除北交所）/ `bj`（北交所单独榜）
- 唯一索引：`(environment, as_of_date, board_kind, pool, security_id)`
- 查询索引：`(environment, as_of_date, board_kind, pool, rank)`

### `trend_daily_runs`

```text
run_id, environment, as_of_date, board_kind, pool, status,
started_at, finished_at, snapshot_id, params_version, params_hash,
stock_list_count, market_stock_list, eligible_count, scored_count,
strong_count, excluded_counts, history, errors[]
```

## 执行与副作用

- `initialize()` 显式创建索引；不在 import 或 API 启动时隐式执行。
- `write_scores()` 使用唯一键 upsert，成功后删除同日期/榜单/池的旧 `run_id` 文档。
- 只写 `environment=dev`；不修改 `stock_day`、`stock_day_qfq`、`stock_day_qfq_canonical`。
- 写入失败写 `failed` 回执；不把部分结果标为完成。
- 生产使用 PyMongo `bulk_write`；测试环境对 mongomock 的兼容回退为逐条 upsert。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
  tests.QASU.trend.test_repository -v
```

使用 mongomock，不连接真实数据库。真实写入见 `run/run_trend_ranking.py --write`。
