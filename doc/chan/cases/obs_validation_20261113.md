# 0 轴观测字段分组胜率（B1 标定）

- 生成：2026-11-13T21:11:26
- 数据：`quantaxis.stock_day`（`adj_mode=raw`），2021-01-01 ~ 2026-11-09
- 标的：请求 30，可用 30
- Horizon：20 根 bar（确认日收盘 → N 根后收盘）
- 口径提醒：信号级为 in-sample 描述性频率，未做样本外验证，不构成收益承诺

## 组合级（实际成交回合）

| 指标 | 值 |
| --- | --- |
| total_return | 0.640765 |
| max_drawdown | 0.088917 |
| round_trips | 104 |
| win_rate | 0.5673 |
| profit_factor | 2.951 |
| exposure_ratio | 0.7846 |
| avg_positions | 3.54 |
| benchmark_total_return（等权买入持有） | -0.039404 |

## 预登记闸门（任一不通过 → 不进入 B2 过滤）

| 字段 | 样本 | 月数 | 早期胜率 | 后期胜率 | AUC | AUC 95% CI | edge | edge 95% CI | 结论 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- | --- |
| pullback_zero.touched | 37 | 22 | +72.22% | +89.47% | 0.4289 | [0.2589, 0.601] | -0.94% | [-0.038166, 0.019598] | **blocked_by_pre_registered_gates** |
| zero_axis.below_zero | 102 | 40 | +77.55% | +81.13% | 0.5657 | [0.4191, 0.7039] | +0.24% | [-0.02095, 0.025309] | **blocked_by_pre_registered_gates** |

闸门明细（True=通过）：

- `pullback_zero.touched` · `n_signals>=250` → False
- `pullback_zero.touched` · `n_months>=24` → False
- `pullback_zero.touched` · `edge_ci_lower>0` → False
- `pullback_zero.touched` · `auc>=0.60_and_ci_lower>0.50` → False
- `pullback_zero.touched` · `oos_sign_consistent` → True
- `pullback_zero.touched` · `tail5_removed_win>=50%` → True
- `pullback_zero.touched` · `drop_share>=20%_and_keep_profit>=60%` → False
- `zero_axis.below_zero` · `n_signals>=250` → False
- `zero_axis.below_zero` · `n_months>=24` → True
- `zero_axis.below_zero` · `edge_ci_lower>0` → False
- `zero_axis.below_zero` · `auc>=0.60_and_ci_lower>0.50` → False
- `zero_axis.below_zero` · `oos_sign_consistent` → True
- `zero_axis.below_zero` · `tail5_removed_win>=50%` → True
- `zero_axis.below_zero` · `drop_share>=20%_and_keep_profit>=60%` → False

## 信号级分组（in-sample 描述性）

| 分组 | 样本 | 胜率 | 95% CI | 均值收益 | 中位收益 | 平均 MAE |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| all_buy_signals | 122 | 77.87% | [69.72%, 84.32%] | +4.72% | +3.93% | -2.19% |
| touched_true | 37 | 81.08% | [65.79%, 90.52%] | +4.34% | +3.17% | -1.39% |
| touched_false | 19 | 73.68% | [51.21%, 88.19%] | +7.12% | +6.57% | -3.03% |
| touched_unavailable | 66 | 77.27% | [65.83%, 85.71%] | +4.25% | +3.93% | -2.40% |
| below_zero_true | 102 | 79.41% | [70.57%, 86.12%] | +4.97% | +4.43% | -2.30% |
| below_zero_false | 20 | 70.00% | [48.10%, 85.45%] | +3.48% | +2.76% | -1.65% |
| stage_startup | 10 | 60.00% | [31.27%, 83.18%] | +2.37% | +1.79% | -1.70% |
| stage_main_up | 0 | — | — | — | — | — |
| stage_pullback | 2 | 100.00% | [34.24%, 100.00%] | +6.61% | +6.61% | -1.06% |
| stage_divergence | 29 | 72.41% | [54.28%, 85.30%] | +2.45% | +2.96% | -2.46% |
| stage_unclear | 81 | 81.48% | [71.67%, 88.44%] | +5.78% | +5.51% | -2.18% |

## 按买点类型

| 类型 | 样本 | 胜率 | 95% CI | 均值收益 |
| --- | ---: | ---: | --- | ---: |
| B1 | 61 | 80.33% | [68.69%, 88.37%] | +5.18% |
| B2 | 55 | 76.36% | [63.65%, 85.63%] | +4.31% |
| B3 | 6 | 66.67% | [30.00%, 90.32%] | +3.82% |
