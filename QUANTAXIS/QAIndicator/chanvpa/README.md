# QAIndicator/chanvpa — 参数、笔级量价、趋势环境、B2 评分

## 职责

纯计算层：参数契约与哈希、笔级量价聚合、趋势环境、B2 评分与信号装配。

不做：取数、缠论结构计算、数据库访问、写文件、下单。

## 组件与入口

| 模块 | 入口 | 作用 |
| --- | --- | --- |
| `params.py` | `ChanVpaParams.load()/from_mapping()/validate()` | 版本化参数、严格字段校验、稳定哈希 |
| `legs.py` | `build_leg_profile(bi, features, index_by_date)` | 笔区间内的量能/实体/影线/回撤度量 |
| `context.py` | `build_trend_context(features, params)` | MA20/60/120、斜率、区间位置、已完成周线趋势 |
| `scoring.py` | `score_b2(inputs, params)`、`build_b2_signal(...)` | B2 100 分评分、硬门槛、22 字段信号（legacy） |
| `score_system.py` | `build_score_system(...)`、`evaluate_gates(...)` | 三评分合成、有序门控、阶段、可信度 |
| `chan_score.py` / `supply_score.py` / `demand_score.py` / `trend_score.py` | 各模块评分 | 4 个纯计算模块 |
| `score_math.py` / `score_system_params.py` | 数学工具 / 参数 | 均线/斜率/MACD、版本哈希 |

数据对象：`LegProfile`、`TrendContext`、`VpaObservation`、`B2Inputs`。

## B2 执行逻辑

1. 校验 `confirm_index` 在特征序列内；
2. 结构：`dt_confirm` 已确认（10）+ 父级一买存在（4）+ 回调不破一买失效价且 ≥3 根（6）；
3. 前期上涨质量：上涨笔 ≥2（4）+ 涨幅 ≥3%（3）+ 无供应事件（3）；
4. 回调缩量：回调均量/上涨均量按 `<0.5/<0.7/<0.9` 分档 15/12/7/0；
5. 回调幅度：**以 B1 低点→回调前高点为基准**，按 `<0.382/<0.5/<0.618` 分档 10/8/5/2；
6. 卖压减弱：No Supply（4）+ 无供应（3）+ 实体收缩（3）；
7. 需求重现：确认日需求增强（8）+ 收盘位置（4）+ 量（4）+ 突破前 5 日高点（4）；
8. 大周期：周线非下跌（3）+ 收盘 > MA20（2）；
9. RR：`(目标-入场)/(入场-止损)`，≥3/≥2.5/≥2/≥1.5/≥1 → 10/9/7/5/2；
10. 汇总：`completeness`、等级（S/A/B/C/D）、硬门槛理由、状态 `completed/partial`。

缺失分项记 `missing`，不加分；`completeness < 0.70` 时 `grade=null`；
任一缺口 → `partial` 且不可执行（D1 决策）。

## 参数

- 需求给定：`minimum_rr=2.0`、`score_a=80`、`score_s=90`、三套权重表、
  `analysis_window_days=730`。
- 沿用 VPA 量价口径：`volume_*`、`close_*_location`、`body_*`、`wide_spread_ratio`、`long_wick_fraction`。
- 工程假设（未验证）：`pullback_volume_*`、`retrace_*`、`down_decay_threshold`、
  `body_shrink_threshold`、`minimum_bars`、`minimum_completeness`。

`analysis_window_days` 约束：`>= minimum_bars` 且 `<= 3650`。

## 副作用

无数据库、无网络、无文件写入（`load()` 只读 JSON）。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QAIndicator/chanvpa -t . -v
```

43 项单测：参数 23（加载/往返/哈希/窗口边界/分档倒置）、笔级 5、
趋势 4、B2 评分与信号 11（满分通过、缩量失败、需求缺失、RR 不足、
回调缺失、周线缺失、回撤基准修正与回退、非法索引、信号字段、partial 不可执行）。

当前默认快照哈希：`d8aa44c9f831a246`。

## 已知限制

- 只实现 B2；B1/B3 未实现。
- 阈值多为工程假设，未做分组/分位验证。
- 评分是规则加权，不是已校准的概率模型。
