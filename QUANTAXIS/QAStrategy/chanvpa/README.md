# QAStrategy/chanvpa — 策略层（B2 单股编排）

## 职责

把取数、缠论结构、VPA 特征/事件、B2 评分装配成一次单标的分析。

不做：取数（在 `QAFetch/chanvpa`）、结构计算（在 `QAIndicator/chan`）、
量价特征（在 `QAIndicator/vpa`）、评分（在 `QAIndicator/chanvpa`）、写库、下单。

## 组件与入口

| 模块 | 入口 | 作用 |
| --- | --- | --- |
| `contracts.py` | `ChanVpaRunContext`、`make_context()`、`STATUS_LABELS` | 运行上下文与状态枚举 |
| `vpa_events.py` | `build_observations(features, params)` | 复用 VPA 规则产出事件视图 |
| `strategy.py` | `ChanVpaStrategy.analyze(loaded, context)`、`locate_b2_legs()` | 单股 B2 编排与笔定位 |
| `insight.py` | `build_insight(analysis, latest_complete_date=...)` | 今日提醒、事件明细、单股资金回测、1-3-5-10-20 日概率 |
| `rank.py` | `ChanVpaRanker.request(RankRequest)` | 沪市 B2 榜单：预筛、完整分析、池化收缩排序、缓存与 warming |
| `phase_store.py` | `PhaseStore.previous/record` | 阶段历史（本地 JSON，不写库） |
| `stream.py` | `collect_ever_confirmed/merge_ever_confirmed` | 逐 bar 流式确认簿 |
| `signal_store.py` | `SignalStore.load/record` | 跨日已确认信号簿（本地 JSON） |
| `validation.py` | `summarize/spearman/quintile_means` | 三评分验证（IC/分位），见 `05-validation.md` |

CLI：`run/analyze_chanvpa.py`（只读，`--security`、`--as-of`、`--window-days`、`--insight`）。

## 执行逻辑

1. `context.validate()`；`prepare_bars` 校验 RAW/QFQ、日历、单位；
2. QFQ 帧 → `RawBar` → `ChanEngine.analyze`（结构）；
3. `calculate_features` + `build_observations`（量价特征与事件）；
4. `build_trend_context`（趋势环境）；
5. 过滤 `type=B2/direction=1/dt_confirm<=as_of` 的信号；
6. 用 `locate_b2_legs` 定位回调笔/前段上涨笔/更早回调笔（只取 `edt<=确认日`）；
7. 由一买观察日→确认日计算前期上涨区间，装配 `B2Inputs`；
8. `build_b2_signal` 产出 22 字段信号；无候选时返回空列表 + 说明；
9. `build_insight` 汇总四区块：事件/提醒来自信号，回测只取可执行 B2，
   概率用全部已确认 B2（复用缠论统计口径）。

## 口径

- 价格 canonical QFQ；量股；`structure_price_basis=qfq`；
- 不输出未确认 B2；不使用确认日之后的数据；
- 同一输入两次结果一致（指纹 + 参数哈希可复核）；
- `partial` 一律不可执行。

## 副作用

只读 MongoDB（行情/日历/清单）；不建索引、不写集合、不下单。

## 验证

```bash
# 策略层（26 项）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QAStrategy/chanvpa -t . -v

# 真实数据（只读，含洞察四区块）
/home/jinghan/.venvs/quantaxis/bin/python run/analyze_chanvpa.py --security SZ:000858 --insight
```

2026-11-17 真实运行：`SZ:000858` 1 个 B2，`score=65 C`，硬门槛因“确认日未出现需求增强”不通过；
`SH:601318` 今日确认但因需求与 RR 不通过（提醒为 warning）；其余抽样无 B2。
洞察：`backtest=unavailable`（0 个可执行）、`probabilities=insufficient_samples`（cohort=1）。
链路可用，但不是有效性证据。

## 已知限制

- 只做 B2；未做组合回测、扫描、信号投递。
- 资金回测只使用可执行 B2；当前真实样本为 0，因此不产出收益曲线。
- `decision_time` 为运行时刻，非 PIT。
- 笔定位按日期取“确认日前最后一笔向下”，与缠论 B2 的段定义可能有边界差异，需在 Phase 2 对照。
