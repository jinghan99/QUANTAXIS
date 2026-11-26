# ChanVPA 口径冻结 v1（Phase 0）

> 本文件冻结 **Phase 0** 的输入、序列与参数口径。评分子项、门槛与目标价在
> Phase 1 补充，且必须新增版本号，不得回改本文件的既有定义。

## 1. 证券身份

- 内部统一为 `MARKET:CODE`（`SH:600000` / `SZ:000001` / `BJ:830799`）。
- 接受 `SH600000` 与 `SH:600000` 两种写法；其他形式（裸 6 位、HK、空格分隔）显式拒绝。
- 缠论 `RawBar.symbol` 使用无冒号形式（`SH600000`），与既有 loader 一致。

## 2. 价格基准

- 结构计算与量价特征**统一使用 canonical 前复权（QFQ）序列**。
- 输出必须携带 `structure_price_basis="qfq"`、`snapshot_id`、`snapshot_kind`、`coverage`。
- 与缠论页面（默认 `adjust=raw`）的数字**不可互换或直接比较**。
- 禁止在 QFQ 快照缺失时回退原始价或旧任务快照；缺失即 `unavailable`。

## 3. 成交量与金额

- 进入策略层的 `volume` 单位是**股（shares）**，由 `prepare_bars` 从百股手换算并校验
  “成交额 / 成交量”落在当日 OHLC 容差内。
- 序列适配层显式要求 `volume_unit="shares"`，拒绝再次换算。
- `amount` 单位为 CNY，必须为正。
- 若区间内存在送转/配股/缩股导致前后量不可比，VPA 输入层标记 `volume_comparable=False`，
  本次分析必须 `unavailable`，不得用缩量/放量结论。

## 4. 日期与时间

- `date` 必须是 `datetime.date`（`Timestamp`、字符串一律拒绝），严格递增、不重复。
- 日线 `RawBar.dt` 取该日 `00:00`（仅作结构时间轴；成交时点语义另由策略层定义）。
- `as_of_date` = 窗口内最后一条**已完成**日线；`slice_as_of` 要求截断后最后一行的日期
  恰好等于 `as_of_date`，否则视为数据未覆盖或请求了非交易日。
- `decision_time` 必须带时区，且不早于 `as_of_date 15:00 Asia/Shanghai`。
- 结构确认只认 `signal.dt_confirm <= as_of_date`；`signal.dt` 只是结构观察日。

## 5. K 线合法性

`to_raw_bars` 逐项校验，任一项失败即 `ChanVpaBarsError`（`status="unavailable"`）：

1. 列名唯一且包含 `date, security_id, open, high, low, close, volume, amount`；
2. 非空、日期类型与顺序正确；
3. 证券身份与请求一致；
4. OHLC/量/额均为有限正实数（拒绝 bool/complex/NaN/Inf/0/负数）；
5. `high >= max(open, close, low)` 且 `low <= min(open, close, high)`。

不做去重、不补日、不猜停牌、不排序修正。

## 6. 参数口径（`parameters_v1.json`）

所有字段必须显式出现；缺字段或未知字段一律拒绝。`minimum_bars=250`、`maximum_bars=2000`
（与 VPA 资源上限一致）。参数来源标注：

| 字段组 | 值 | 来源 |
| --- | --- | --- |
| `minimum_rr=2.0`、`score_a=80`、`score_s=90`、三套权重表 | 见 JSON | **需求给定** |
| `analysis_window_days=730` | 730 自然日（约 485 根） | **需求给定（2026-11-17 用户确认）**；界面须展示并允许调整 |
| `volume_high/ultra/low`、`close_*_location`、`body_*`、`wide_spread_ratio`、`long_wick_fraction` | 1.5/2.5/0.7、0.7/0.3、0.5/0.3、1.5、0.6 | 沿用 VPA 量价口径 |
| `pullback_volume_*`、`retrace_*`、`down_decay_threshold`、`body_shrink_threshold` | 0.5/0.7/0.9、0.382/0.5/0.618、0.8、0.9 | **工程假设**（需求给出的分档方向，未验证） |
| `atr_stop_multiplier=0.0` | 0.0 | 默认不叠加 ATR 缓冲；需求允许但未要求 |
| `score_b/c`、`minimum_completeness=0.70` | 70/60、0.70 | 需求给等级表；0.70 与缠论 V2 一致 |

`scores_s/a/b/c` 必须严格递增；`minimum_completeness` 低于该值时 `grade=null`。
`analysis_window_days` 必须 `>= minimum_bars` 且 `<= 3650`，防止回看窗口短到算不出结构、
或长到无界。

### 6.1 窗口口径与调整建议

窗口是**滚动回看长度**，不是数据上限：终点始终是分析日的最后一条完整日线，
起点 = 终点 − `analysis_window_days`。

| 取值 | 约合根数 | 适用 | 代价 |
| --- | ---: | --- | --- |
| 365 | ~242 | 只看最近一年 B2；快速扫描 | 常低于 `minimum_bars=250`，多数证券会 `unavailable`，**不建议** |
| **730（默认）** | ~485 | B2 回调与常规结构分析 | B1 的「≥2 中枢」仍可能不足 |
| 1095 | ~728 | B1/B3 需要更完整中枢序列 | 计算更慢，早期结构与当前相关性下降 |
| 1825–3650 | ~1215–2430 | 专项长历史研究 | 接近/超过 `maximum_bars=2000` 会被截断或拒绝，须显式确认 |

调整建议（界面上随数值给出）：

- 调小（<730）：只用于“最近形态”快速查看，必须提示 `minimum_bars` 可能不满足；
- 调大（>730）：仅当结论依赖长中枢/长趋势时使用，并同时展示实际根数与覆盖区间；
- 任何调整都必须回显 `params_hash` 与 `analysis_window_days`，使结果可复现；
- 研究验收统一用 730，**不得**因为结果不理想而单独调窗后重跑同一段数据（属数据窥探）。

## 7. 参数哈希

```
canonical_json = json.dumps(normalize(snapshot), sort_keys=True,
                            separators=(",", ":"), allow_nan=False)
params_hash    = sha256(canonical_json.encode("utf-8")).hexdigest()[:16]
```

- `normalize` 将所有浮点四舍五入到 6 位小数；
- 元组在快照中输出为数组；
- `version` 参与哈希；
- **v1 冻结前的调整**（含本轮的 `analysis_window_days` 入参）已记录在文档中；
  一旦产出可引用的研究结果，任何数值变动都必须升级 `version`；
- 当前 v1 哈希（默认快照）：`d8aa44c9f831a246`。

## 8. 状态枚举

| 值 | 中文 |
| --- | --- |
| `completed` | 已完成 |
| `partial` | 部分可用 |
| `degraded` | 降级 |
| `unavailable` | 不可用 |
| `unsupported` | 不支持 |
| `failed` | 失败 |

## 9. 运行上下文

`ChanVpaRunContext` 独立于 VPA 的 `RunContext`（后者写死 `strategy_id == "vpa"`）。
校验项：

- `strategy_id == "chanvpa"`、`environment == "dev"`；
- `decision_time` 带时区且 ≥ `as_of 15:00`；
- `trading_dates` 升序去重且以 `as_of_date` 结尾；
- `calendar_evidence` 为显式 `Evidence`，`observed_through == as_of_date`，
  `available_at <= decision_time`。

## 10. 本文件的范围

本文件只冻结**输入、序列、参数与上下文**口径。B2 评分、硬门槛与目标价已在
Phase 1 实现，口径见 [`02-b2-model.md`](02-b2-model.md)。

仍不包含：

- B3/B1 评分、组合回测、全市场扫描、信号投递；
- HTTP 接口、页面、MongoDB 集合与索引；
- PIT 可得性验证（当前 `decision_time` 为运行时刻，属回顾性重建）。

## 11. 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QAIndicator/chanvpa -t . -v
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QAData/chanvpa -t . -v
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QAStrategy/chanvpa -t . -v
/home/jinghan/.venvs/quantaxis/bin/python doc/chanvpa/cases/preflight_series.py
```

2026-11-17 实测：三套单测共 53 项通过（参数 23 / 序列 19 / 上下文 11）；
默认窗口（终点=最新完整交易日 `2026-11-16`，回看 730 天 → `2024-11-16`）下 10 只中
`completed=8`、`unavailable=2`、`failed=0`，不可用原因为日历覆盖不足与量口径不可比各 1，
无静默回退。
