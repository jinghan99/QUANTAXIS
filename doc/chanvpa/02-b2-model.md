# B2 评分实现口径（Phase 1）

> 对应代码：`QUANTAXIS/QAIndicator/chanvpa/scoring.py`；参数：`parameters_v1.json`。
> 本文件描述**实际实现**，与需求文本的差异以“实现说明”为准。

## 1. 输入

| 输入 | 来源 | 说明 |
| --- | --- | --- |
| `signal` | `ChanEngine` | 只接受 `type=B2`、`direction=1`、`dt_confirm <= as_of` |
| `parent` | 由 `evidence.b1_uid` 反查 | 前期一买；缺失则结构不成立 |
| `features` | `calculate_features` | 逐根量价特征，基线严格 trailing |
| `confirm_index` | 确认日 | 需求增强按确认日收盘评估 |
| `up_leg` / `pullback_leg` / `prior_pullback_leg` | `legs.build_leg_profile` | 段级量能/实体/影线 |
| `advance_low/high` | B1 观察日→确认日的实际区间 | 回撤与目标价基准 |
| `observations` | `vpa_events.build_observations` | 复用 VPA 现有事件 |
| `trend` | `context.build_trend_context` | 日线均线/位置 + 已完成周线 |

## 2. 分项实现

| 键 | 满分 | 实现 |
| --- | ---: | --- |
| `chan_b2_structure` | 20 | 已确认 10 + 父级 B1 存在 4 + 回调低点高于 B1 失效价且回调 ≥3 根 6 |
| `prior_advance_quality` | 10 | 上涨笔 ≥2（4）+ 上涨笔涨幅 ≥3%（3）+ 上涨段无供应事件（3） |
| `pullback_volume_contraction` | 15 | 回调均量/上涨均量 `<0.5`:15、`<0.7`:12、`<0.9`:7、否则 0 |
| `pullback_depth` | 10 | 回撤 `<0.382`:10、`<0.5`:8、`<0.618`:5、否则 2 |
| `pullback_supply_weakening` | 10 | No Supply（4）+ 无供应事件（3）+ 实体收缩 ≤0.9（3） |
| `demand_return` | 20 | 确认日需求增强（8）+ 收盘位置 ≥0.7（4）+ 量 ≥ 前 5 日均量（4）+ 收盘突破前 5 日高点（4） |
| `higher_timeframe` | 5 | 周线非下跌（3）+ 收盘 > MA20（2） |
| `risk_reward` | 10 | RR ≥3:10、≥2.5:9、≥2:7、≥1.5:5、≥1:2 |

### 2.1 回调幅度基准（重要修正）

**问题**：早期实现用“最后一笔上涨”作基准。真实数据里最后一笔可能只有 2% 的区间，
而回调走了 8 根，算出的回撤是 **188%**，无法解释。

**现行口径**：以“前期上涨段”为基准——自一买观察日到确认日的实际最低/最高价：

```
retrace = (advance_high - pullback_low) / (advance_high - advance_low)
```

同一只证券修正后回撤为 **93.17%**，与“回调几乎回到一买低点”的直观一致；
分数仍落在“回调较深”档（2 分），说明修正的是**可解释性**，不是掩盖结论。

仅当一买缺失或区间无效时，才退回最后一笔，并在 `data_gaps` 中保留缺口。

### 2.2 需求增强

两个来源取“或”：

1. VPA 单根需求：`relative_volume ≥ 1.3`、`close_location ≥ 0.7`、
   `body_fraction ≥ 0.5`、`close > previous_close`；
2. 确认日存在需求类事件（`upward_price_volume_confirmation`、`hammer` 等）。

单根放量、单根长下影、单日缩量都不单独构成需求。

### 2.3 入场、止损与目标（RR 口径）

| 字段 | 定义 |
| --- | --- |
| `entry_reference` | 信号确认日收盘（仅研究参考）；回测成交用**下一交易日开盘** |
| `stop_price` | 结构失效价：B1/B2 为结构低点减 `0.5×ATR`；B3 为中枢 `ZG` |
| `target_price` | B1：最近中枢 `ZG`；B2：前期上涨段高点（缺失时 120 日高点）；B3：`ZG + (ZG-ZD)`（缺失时 120 日高点） |
| `RR` | `(target - entry) / (entry - stop)`，要求 `stop < entry < target`，否则 `rr=null` |

禁止用分型极值直接当作成交价；风险距离必须大于 0。

## 3. 硬门槛（全部满足才可执行）

1. `dt_confirm` 存在且 `<= as_of`；
2. 父级一买存在；
3. 回调低点 > 一买失效价（若有）；
4. 回调量比 < 0.9；
5. 确认日出现需求增强；
6. 回调期供应事件 < 2；
7. `RR >= 2.0`；
8. `completeness >= 0.70`；
9. `status == completed`（存在任何 `missing`/`partial` 分项即为 `partial`，不可执行）。

`executable` 还需等级为 `S` 或 `A`。

## 4. 状态与等级

- 任一非关键分项缺失（如周线不足、实体收缩不可算）→ `status=partial`，`executable=false`（D1 决策）；
- 关键分项缺失（结构/缩量/回撤/需求/RR）→ `partial` 且 `data_gaps` 明确；
- `completeness < 0.70` → `grade=null`；
- 无 B2 候选 → 整体 `completed` + 空列表 + 说明，不伪造信号。

## 5. 真实运行结果（2026-11-17，730 天，canonical QFQ）

```bash
run/analyze_chanvpa.py --security SZ:000858
```

输出摘要：

```
status completed bars=484 window 2024-11-18~2026-11-16
2026-11-16 B2 score=65.0 C retrace=0.9317 volratio=0.6479 rr=7.823 exec=False
  gate False ['确认日未出现需求增强']
  vpa {'demand': False, 'supply': False, 'absorption': False, 'no_supply': False, 'no_demand': False}
```

其余抽样（SH:600000 / SZ:000001 / SH:601899 / SH:600519 / SZ:300059）无 B2；
SH:601318 有 B2 但 `需求增强` 与 `RR 0.73` 两项不通过。**没有把不合格结构说成买点。**

## 6. 洞察四区块（`insight.py`）

| 区块 | 实现 |
| --- | --- |
| 今日事件提醒 | 数据日新确认 B2（可执行→info；未过门槛→warning）、近 10 根内失效（critical）、近 5 根内待确认（warning）；`is_today` 由最新完整交易日判定 |
| 事件明细 | 已确认 B2 的观察日/确认日/评分/等级/触发价/止损价/当前状态（confirmed/invalidated）/未过门槛原因 |
| 单股资金回测 | **只**使用可执行 B2，复用 `QAStrategy/chan/insight.single_stock_backtest`（同一撮合、费用、T+1、台账） |
| 后续涨跌概率 | 复用 `horizon_probabilities`，队列为全部已确认 B2，1/3/5/10/20 日；条件样本不足时**降级为全样本基准率**并标注 `degraded`/基准样本量 |
| 当前建议概率 | 由 5 日（缺失时 3/10/1/20）概率给出买入（上涨）/卖出（下跌）/持平，附结构状态与评分；历史频率，不是交易指令 |

真实运行（2026-11-22，SH:601318）：B2 未过门槛（66/C），
`recommendation` 为“未过门槛 · 5 日” → 买入 52.81% / 卖出 47.19% / 持平 0.00%（基准率降级，
基准样本 481）；回测回退“结构口径”并给出 +1.38% / 回撤 0.52% / 0 回合，明确标注仅研究。
**没有已确认 B2 时仍不给收益曲线，概率只用基准率并标注降级。**

### 6.1 无 B2 时的空态回退（2026-11-22）

很多股票在 730 天窗口内连 B1 都没有，因此不可能有 B2。页面不再只显示空白，而是：

| 区块 | 无 B2 时展示 |
| --- | --- |
| B2 信号 | 当前结构摘要：趋势/中枢数/笔数/收盘相对中枢位置；窗口内 B1–S3 计数；明确说明“无 B2 → 不生成买点/评分/策略回测” |
| 今日事件提醒 | 数据日无事件时，补充“最近量价事件”（来自 VPA 事件流） |
| 事件明细 | 回退为最近 10 条量价事件（需求/供应/承接/止跌止涨/派发警示），状态中文化 |
| 单股资金回测 | 回退为**同期买入持有基准**（收益/最大回撤/根数），明确标注“不是策略收益” |
| 后续涨跌概率 | 显示全样本基准率，标签为“基准率（无信号样本）”，不再显示 `—` |

这些回退只用于解释现状，**不会**把基准或量价事件包装成买卖点。

## 7. 未实现 / 已知限制

- 未做 B3/B1、未做组合回测、未做全市场扫描；
- `decision_time` 为运行时刻，非 PIT；
- 回撤基准依赖一买观察日，若一买缺失则退回单笔，精度下降（会在 `data_gaps` 体现）。
