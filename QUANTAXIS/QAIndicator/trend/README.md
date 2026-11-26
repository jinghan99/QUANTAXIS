# QAIndicator / Trend

## 职责

趋势榜三因子的纯数值计算，不读数据库、不决定股票池、不排序。

入口：`factors.py`；参数契约：`params.py`（`TrendProfile`，由策略层复用）。

- `params.py`：版本化参数数据类与校验，不包含具体榜单预设。
- `compute_factor1(closes, window, min_valid)`：对数价格回归斜率 × R²，年化斜率截断到 `[-2, 3]`。
- `compute_factor2(closes, window)`：带方向 Kaufman 效率比。
- `compute_factor3(closes, profile)`：MA5/10/20/60 或 MA5/10/20 的 4 条件结构分。
- `compute_factors(closes, profile)`：输出三因子与 MA/斜率/R²/ER 明细。
- `winsorize`、`percent_ranks`、`ema_next`：合成与平滑工具。

## 口径

- 输入是升序前复权收盘价，单位 CNY。
- 因子 1 使用最近 `window` 个有效收盘价；不足 `min_valid` 返回 `None`。
- 因子 2 需要 `window + 1` 个收盘价；`path=0` 时 ER=0。
- 因子 3 最少 bar：`long_60` 65 根，`launch_20` 25 根。
- `percent_ranks` 使用平均排名，范围 0–1；并列值相同。
- 不补值、不默认评分、不修改输入。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
  tests.QAIndicator.trend.test_factors -v
```

构造线性/平坦/震荡序列覆盖正常、边界与不足样本；真实数据结果由 `run/run_trend_ranking.py --dry-run` 复核。
