# 缠论策略层（QAStrategy/chan）

依赖 `QUANTAXIS/QAIndicator/chan` 的结构与信号结果。只做**单标的、多头、
全仓**的最小闭环，不接交易网关、不写数据库。

> ## 口径警示（2026-11-15，必读）
>
> 下面「历史研究结果」里的正收益**来自事后结构筛选**：回测消费的是窗口末端的
> 最终结构，而实盘只能看到当日重算的结果。按 `dt_confirm` 逐日重算并保留
> 「曾经确认过」的信号（`stream.py` 流式信号簿）后：
>
> | 口径 | 232 只组合收益 | Calmar |
> | --- | ---: | ---: |
> | 最终结构（旧报告） | +223.44% | 11.24 |
> | 流式信号簿 + `b1_mode=loose` | **−4.80%** | **−0.12** |
> | 流式信号簿 + `b1_mode=strict` | **−19.52%** | **−0.90** |
>
> 证据：`doc/chan/cases/pit_audit_20261115.md`（130/1769 检查点存在信号消失）、
> `doc/chan/cases/stream_audit_20261115.md`、`doc/chan/cases/portfolio_stats_20261115_incremental.md`
> （组合层年化超额 −5.16%，p=0.75）、`doc/chan/cases/confirmation_20261115_incremental.md`
> （预登记封存窗口 **FAIL**）。旧数字只保留作方法学对照，**不得当作策略有效性的证据**。

## 模块

| 模块 | 职责 |
|---|---|
| `costs.py` | 佣金/印花税/过户费/滑点，涨跌停价 |
| `broker.py` | 账户、持仓、T+1、整手、涨跌停不可成交 |
| `backtest.py` | 信号 → 挂单 → 次日开盘成交 → 净值 → 绩效 |
| `metrics.py` | 总收益、年化、最大回撤、胜率、盈亏比、暴露度 |
| `audit.py` | 逐笔台账：买卖配对成回合、补齐证券身份、核对净值/现金/盈亏/指标 |
| `insight.py` | 策略洞察：事件、今日提醒、单股资金回测、1/3/5/10/20 日条件概率 |
| `stream.py` | 流式信号簿：按 `as_of` 逐点重算、保留「曾确认」信号，`QA_PERSISTENCE=incremental` 开关 |
| `board.py` | 池化概率、榜单打分（`legacy` 四项加权 / `eb` 经验贝叶斯）、分位分档与名额上限 |
| `portfolio.py` | 组合回测：共享资金、并发上限、T+1、涨跌停、容量与冲击；`rank_weighting` 按强度排序 |
| `kernel.py` | **共享撮合内核**：`MatchState.execute_day`（卖→买→收盘→净值→委托），回测与模拟盘同一实现 |
| `scan.py` | 全市场扫描编排（池化概率、V2 评分、分档），不处理 HTTP 与缓存 |
| `score_v2.py` | 《评分系统 V2.0》四模型评分（B1/B2/B3/T4）、等级、硬性过滤与数据完整度 |
| `paper.py` / `paper_job.py` | 模拟盘撮合与本地台账（`orders_*` / `fills_*` / `account_*`），支持账户续跑 |
| `metrics.py` | 绩效与统计：日收益、月份块 bootstrap、Holm 校正、信息比率、几何年化 |

## 执行逻辑

1. `t` 收盘后读取 `ChanResult.signals`；
2. 买点（B1/B2/B3）且空仓 → 挂 `buy`；卖点（S1/S2/S3）且持仓 → 挂 `sell`；
3. `t+1` 开盘按开盘价成交，含滑点与费用；
4. 买入当日不可卖（T+1），涨停不买、跌停不卖；
5. 收盘价跌破信号的 `price_invalidate` → 下一开盘卖出（退出原因 `invalidation_stop`）；
   收盘价从持仓期最高收盘回撤超过 `trail_pct` → 下一开盘卖出（退出原因 `trailing_stop`，可能是盈利离场）；
6. 每日按收盘价记净值，输出绩效。

## 约束与已知近似

- **只做多、单标的、全仓**：不加仓、不做空、不做组合。
- **涨跌停比例**统一由 `limit_ratio` 配置（默认 10%），未按 ST/创业板/科创板/北交所自动区分。
- **成交假设**：以次日开盘价成交，不模拟盘中滑点与部分成交。
- **退出原因**：每笔卖出写 `reason` = `trailing_stop` / `signal_S1|S2|S3`，可选开关开启后追加 `invalidation`（C-8.14 失效离场）或 `zs_retrace`（结构回落进中枢）；同时带 `stop_price`/`peak_price`；`to_dict()` 输出 `exit_reason_counts`（A2）。基线实测 104 回合中 `trailing_stop=97`，说明当前策略实质是「买入 + 回撤触发离场」。
  存储原因统一为 `trailing_stop`（不影响统计口径）；**展示层按平仓收益率区分**：
  盈利 → 「移动止盈」、亏损 → 「移动止损」（`shared/utils/chanLabels.chanExitLabel`）。
- **停牌**：数据缺失时不生成 K 线，回测自然跳过；未处理复牌跳空。
- **除权**：结构与成交共用同一价格序列，复权口径由上游保证。

## 信号榜评分（V2.0，2026-11-17）

榜单按 `score_v2` 质量分排序（同分按 60 日动量），等级 S+/S/A 进买入榜、B/C 进观察榜；
B1 为左侧、B2/B3/趋势延续（T4）为右侧，页面可「仅右侧」筛选。60 分钟子项按
`stock_min` 实际数据计分（无数据才记 missing）。详见 `doc/chan/08-score-v2.md`。

## 统计口径（Wave 4，2026-11-15）

- 主指标从「每腿均值」改为**组合层日超额**（组合日收益 − 同池等权基准日收益）；
- 区间用**月份块 bootstrap**（2,000 次，自然月为块），多个假设用 **Holm-Bonferroni**；
- 预登记封存窗口（≥2025-11-14）走 `run_confirmation.py`，门禁不过即 `FAIL`；
- 试验登记：`doc/chan/cases/trials.jsonl`（`python doc/chan/cases/trials.py holm`）。

```bash
# 撮合内核等价性（portfolio vs paper、分段续跑）
QA_PERSISTENCE=incremental python doc/chan/cases/run_kernel_equivalence.py

# 组合层统计（仅读库；写本地报告）
QA_PERSISTENCE=incremental python doc/chan/cases/run_portfolio_stats.py --limit 0
QA_PERSISTENCE=incremental python doc/chan/cases/run_confirmation.py --limit 0
python doc/chan/cases/run_sample_budget.py      # 单股样本充足性预算
python doc/chan/cases/run_score_calibration.py  # 评分样本外 Brier / 分位单调性
```

## 验证

```bash
# 策略层测试
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover \
    -s tests/QAStrategy/chan -t . -v

# 端到端（结构 → 信号 → 回测）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
    tests.QAStrategy.chan.test_end_to_end -v

# 逐笔台账与对账（纯计算）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
    tests.QAStrategy.chan.test_trade_audit -v
```

测试覆盖：费用公式、滑点、涨跌停价、T+1、整手、资金不足、涨停拒买、
跌停拒卖、止损开关、次日成交时序、绩效字段、端到端至少一笔成交；
逐笔台账另覆盖买卖配对、未平仓、止损原因、金额不一致和指标对账。

## 逐笔台账与对账（`audit.py`）

```bash
# 默认 30 只、2021-01-01 ~ 今天、raw 日线、trailing 8%
/home/jinghan/.venvs/quantaxis/bin/python doc/chan/cases/verify_chan_trades.py

# 指定标的/区间
/home/jinghan/.venvs/quantaxis/bin/python doc/chan/cases/verify_chan_trades.py \
    --symbols 600000,000001 --start 2024-01-01 --end 2026-11-12
```

- 只读 `stock_day`，不写 MongoDB；输出 `doc/chan/cases/chan_trades_<时间戳>.{json,csv,md}`。
- JSON 包含每个标的的全部回合、成交、对账项；CSV 一行一个回合，含买入/卖出日期价格、股数、费用、退出原因、净盈亏、持仓自然日/K 线根数。
- `audit_backtest()` 核对：现金+持仓市值=期末净值、已实现+未实现=权益变化、总收益/回撤/回合数/胜率/盈亏比/暴露度/平均持仓与 `metrics` 一致、T+1、费用为正、买卖一一配对、成交额=价格×股数。
- 单标的成交对象未写 `symbol`，台账按 `result.symbol`/bar 补齐并规范为 `SH:600000`。
- 期末未平仓单独列出：计入净值，但不计入胜率/盈亏比。
- 任一检查失败时脚本返回非 0，报告逐项列出期望值/实际值，不能宣称验证通过。

## 策略洞察（`insight.py`）

- `build_events()`：把 B1/B2/B3/S1/S2/S3 转成事件（观察日、确认日、方向、状态、触发/失效价、强度、证据）。
- `build_alerts()`：数据日新确认、最近 5 根 K 线待确认、回测持仓移动止损/跌破失效价提醒；无事件时显式空。
- `single_stock_backtest()`：复用 `run_backtest` + `audit_backtest`，返回指标、资金曲线、逐笔回合与对账。
- `horizon_probabilities()`：1/3/5/10/20 个交易日；只统计确认日之后已走完 horizon 的信号，
  按“同类型 → 同方向 → 全样本基准”降级；展示样本量、基准、Wilson 95% 区间。
- 该方法为**样本内描述性频率，未做样本外验证**；不构成收益承诺。HTTP 适配在 `GET /chan/insight`。

## 调优档位（`profiles.py`）

```python
from QUANTAXIS.QAStrategy.chan.profiles import trading_params, tuned_v1
params = trading_params()   # zs_basis=bi
cfg = tuned_v1()            # trailing 8%
```

真实行情逐笔复核（30 标的、单标的全仓等权、raw 日线、`trailing 8%`，
2021-01-01 ~ 2026-11-12，2026-11-12 生成并逐项对账）：

| 区间 | 策略平均 | 买入持有平均 | 策略平均回撤 | 已平回合 / 未平 |
|---|---|---|---|---|
| 全区间 | +25.65% | -4.53% | 21.33% | 260 / 11 |
| 样本内 2021-2023 | +8.47% | -27.98% | 17.01% | 148 / 11 |
| 样本外 2024-2026 | +10.21% | +23.89% | 11.82% | 83 / 11 |

> 数据与逐笔明细：`doc/chan/cases/chan_trades_20261112_214358.{json,csv,md}`。
> 胜率/盈亏比只统计已平仓回合；未平仓计入净值。此前文档中的 +50.4%/+20.2%/+17.7%
> 来自不同调优/窗口组合，已被本次可复核结果取代。

以下为其他配置的历史研究结果，未纳入本次逐笔对账：

### 因果确认（`confirm_by_breakout`）

信号 bar 的极值被后续 K 线突破时才确认，回测只认 `dt_confirm`，避免"抄在最低点"的前视。

210 只股票池（`stock_list` 抽样、剔除 ST），因果确认后：

| 窗口 | 策略平均 | 策略中位 | 买入持有平均 | 持有中位 | 策略回撤 | 持有回撤 |
|---|---|---|---|---|---|---|
| 2021-2023 | +14.8% | +6.8% | -3.4% | -11.9% | 15.2% | 54.2% |
| 2024-2026 | +24.0% | +13.4% | +7.7% | -4.1% | 15.1% | 52.7% |

组合层（共享资金、max_pos=10）：样本外 +146.6%，回撤 11.3%，Calmar 13.0；
同期等权买入持有 +7.8%，回撤 28.0%。

> 注意：组合绝对收益偏高，仍受未复权与容量约束影响。

### 容量与幸存者偏差压力测试

- 单笔 ≤ 当日成交额 5%，冲击成本 = 0.10 × 参与率
- 股票池追加 65 只退市股（合计 275 只）

| 窗口 | 场景 | 总收益 | 回撤 | Calmar |
|---|---|---|---|---|
| 2024-2026 | 等权买入持有 | +0.2% | 27.6% | 0.01 |
| 2024-2026 | 无容量限制 | +140.2% | 11.7% | 11.99 |
| 2024-2026 | 容量+冲击 | +120.9% | 13.4% | 9.03 |

成本与退市股未解释掉超额收益，但绝对收益仍需独立数据复核。

### 0 轴观测（`obs-v1`，C-8.15）

- `Signal.evidence["obs"]` 记录 `zero_axis` / `pullback_zero` / `last_leg_vs_first_leg` /
  `reclaim_zero` / `trend_stage`；**不参与买卖点判定**，`SIG-` uid 与 `params_hash` 不变。
- `ranking.rank_signals(..., prefer_stage=False)`：默认关闭；开启后只在**同一确认日**内
  按 `startup → pullback → main_up → divergence → unclear` 排序，确认日仍是第一排序键。
- 分组胜率与预登记闸门：`doc/chan/cases/obs_validation_20261113.md`。
  结论：**闸门未通过**（样本量、edge、AUC 均不达标），因此**不启用 0 轴过滤**。

## 明确未实现

- 基准对比（沪深300 / 等权 / 随机信号）
- 参数网格与样本外切分
- 多标的组合与仓位分配
- 组合层逐笔台账（当前组合卖出 `reason` 统一为 `signal`，部分成交未按回合拆分）

## 信号消息（signals.py）

`signals.py` 把日线买卖点转成消息中心可投递的 `SignalMessage`，由
`QAStrategy/signals/service.py` 按「持仓/自选」范围调用：

- `ChanSignalAnalyzer.analyze()`：最后完整交易日 + 近 730 天原始价，逐只重算；
  已确认信号按 `confirmed_on` 落在最近 `lookback_bars` 根 bar 内，
  待确认信号按 `observed_on` 落在 `pending_bars` 根 bar 内；
- `build_messages()`：看空确认（或持仓看空）`critical`、看空待确认 `warning`、
  看多 `info`；消息带触发价、失效价、强度、阶段，链接到
  `/strategies/chan?security=SH:600018`；
- 不写库、不下单，全市场重算不在投递任务里执行（见 `QAStrategy/signals/README.md`）。

测试：`python -m unittest tests.QAStrategy.chan.test_signal_messages -v`。
