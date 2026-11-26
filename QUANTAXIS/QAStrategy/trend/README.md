# QAStrategy / Trend

## 职责

趋势榜与趋势启动榜的股票池过滤、截面排名、EMA、滞回、标签和运行编排。

入口：`TrendService`（`service.py`）；榜单预设：`params.py`；参数契约：`QAIndicator/trend/params.py`；过滤：`universe.py`；评分：`scoring.py`。

## 两个榜单

| 榜单 | `board_kind` | 窗口 | 均线条件 |
| --- | --- | --- | --- |
| 中期趋势榜 | `long_60` | 60 日 | Close>MA20、MA5>MA10>MA20、MA20>MA60、MA60(t)>MA60(t-5) |
| 趋势启动榜 | `launch_20` | 20 日 | Close>MA5、MA5>MA10>MA20、MA20(t)>MA20(t-5)、MA5(t)>MA5(t-3) |

两个榜单各自过滤、缩尾、百分位排名、EMA 和强趋势状态，互不共用。北交所从 `main` 池剔除，单独在 `bj` 池排名。

## 执行逻辑

```text
TrendService.run(as_of, dry_run)
  -> 读取 stock_list / canonical 元数据 / 交易日历 / 最近 100 个交易日 QFQ bars
  -> 按 profile + pool 过滤（上市、ST、停牌、缺口、流动性、一字板）
  -> 计算三因子
  -> 1%/99% 缩尾 + 百分位排名
  -> raw_score = 100 × (0.45×f1 + 0.30×f2 + 0.25×f3)
  -> 读取上一交易日 ema3_score / in_strong_list
  -> EMA3、强趋势滞回、标签
  -> 排序并写 trend_daily_scores / trend_daily_runs
```

`run_if_due()` 是调度入口：检查日线任务终态、canonical 覆盖、已有运行，就绪后执行两个榜单。

## 调度

- 日线采集启用时默认注册，工作日 18:00–23:59 每 30 分钟轮询，`Asia/Shanghai`，`max_instances=1`。
- 就绪条件：全市场日线任务终态（或 `stock_day` 覆盖 ≥90% 的终态回退）、canonical 覆盖 ≥90%、当日未完成。
- `QA_ENABLE_TREND_RANKING_JOB=0` 关闭；CLI 可手动执行。


## 数据与边界

- 只使用 `dev-qfq-canonical` 前复权日线；不换源、不把 RAW 当 QFQ。
- 当前 ST、上市状态和股票池是当前截面，不是历史 PIT；不能直接用于历史回测。
- 趋势分是各自池内百分位，不是绝对强度；强趋势还要求 `slope>0`、`R²≥0.6`、`Close>MA20`。
- 不是买入推荐，不创建账户、不下单。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
  tests.QAStrategy.trend.test_universe \
  tests.QAStrategy.trend.test_scoring \
  tests.QAStrategy.trend.test_service -v

/home/jinghan/.venvs/quantaxis/bin/python run/run_trend_ranking.py \
  --as-of 2026-11-25 --dry-run
```

`--dry-run` 不写库；`--write` 才写入两个趋势集合。
