# 龙头战法 v2 规格

> 2026-12-12：按《股市极客思考录》对齐后升级到 `dragon_v2`。
> 变更点：只做概念板块、防守行情不交易、T9 降为普通风险项、第二春回撤区间 0.5–0.618、
> 补充龙一/龙二/跟风角色、率先涨停改为可关闭门槛。旧 v1 参数仍可按版本号读取。

## 1. 目标与边界

把“行情 → 最题材 → 龙头候选 → 顶部风险 → 第二春”落成可解释因子。只读研究，不交易、不承诺收益。

## 2. 时间与身份

- `as_of_date`：决策日，默认 `stock_day` 最近完整交易日。
- `bar_date`：数据日；只用完整收盘 bar。
- `fetched_at`：采集时间，不参与排序。
- `security_id`：`SH:600000` / `SZ:000001` / `BJ:830799`。

## 3. 涨跌停

| 板块 | 比例 |
| --- | --- |
| 主板 | 10% |
| 创业板 300/301、科创板 688 | 20% |
| 北交所 | 30% |
| 主板 ST（名称前缀代理） | 5% |

除权日使用 `stock_xdxr`（category=1）识别并跳过该日的涨跌停/收益计算；不做复权价重算，属已知近似。

## 4. 因子

### 行情开关 M1–M9
- M1 上涨家数占比；M2 涨跌幅中位数；M3/M4 涨停/跌停家数；M5 连板高度（近 20 个交易日窗口）。
- M6 昨日涨停今日表现；M7 炸板率（日线近似）；M8 成交额分位（`stock_day` 近 250 日总成交额）；M9 指数均线结构（`index_day` 000001/000300/399001，MA20/MA60）。
- 状态：进攻 / 中性 / 防守；M8/M9 缺数据时为 `null`，不参与状态判定。
- `regime_gate=True` 时，防守行情按书中“轻仓”处理：只允许 `role=龙一/龙二`，标 `position_scale=0.30`；其余候选保留展示但 `tradable=false`，`gate_reason` 写明原因。
- 进攻/中性行情 `position_scale=1.0`；顶部风险与可选的率先门槛始终不可交易。

### 龙头 D1–D13
- D1 涨停；D2 板块内涨幅分位；D3 板块涨幅第一；D4 连板高度。
- D5 成交额分位；D6 量能放大；D7 领涨持续度；D8 相对板块超额。
- D9 抗跌性；D10 低价代理；D11 次新（`listed_days <= 60`，来自 `stock_day` 首日）；D12 题材大小（板块成员数）；D13 率先涨停（近 `first_limit_lookback=20` 日）。
- 合成权重：D1 0.26、D2 0.16、D3 0.10、D4 0.10、D5 0.08、D7 0.06、D8 0.05、D9 0.05、D10 0.04、D11 0.04、D12 0.02、D13 0.04。
- D9 无板块下跌日时取 0.5 中性；D13 分母为有首板的成员数。

### 顶部 T1–T9
- T1 连续大阴线；T2 大跌未收复；T3 高位长影线小实体；T4 单根夸张影线。
- T5 乌云盖顶；T6 节奏破坏；T7 量能过热；T8 涨幅透支；T9 跌破 MA10。
- T8 使用 `min(60, 现有历史)` 低点；不足 20 根时显式列入 `unavailable`，不静默当 0。
- 硬信号（退出/回避）：`T1&T2`、`T5`；由 `top_hard_signals` 配置控制。
- T9（跌破 MA10）自 v2 起只作为普通风险权重项，不再单独触发硬信号。
- T10/T11 分时、T12 停牌/监管未实现。

### 第二春 S1–S10
- S1 A 浪涨幅；S2 A 浪涨停占比；S3 跳空数；S4 回撤比例；S5 洗盘时长；S6 缩量。
- S7 突破 A 浪高点且放量（成交额 > 1.5×20 日均额）；S8 起涨点火；S9 跌停后；S10 长下影。
- 第二春状态只在 `gain_ok`（A 浪涨幅 >= `second_wave_min_gain`）且 `retrace_in_zone`（回撤位于 `second_wave_retrace_low=0.5` – `second_wave_retrace_high=0.618`）时进入 `breakout`/`triggered`；否则 `washing` 或 `none`，避免弱 A 浪误报。
- 状态：`none/washing/triggered/breakout`。

## 5. 板块与角色

- 题材口径只取概念板块：`board_kinds=("concept",)`；行业板块不参与选股（书：锁定最题材）。
- 角色按板块内评分顺序补充，不改变 `stage`：
  - 板块内首个涨停且评分最高 → 龙一；次高涨停 → 龙二；其余涨停 → 涨停跟风；未涨停 → 跟风。
- 同一证券属于多个板块时，每个板块各自计算角色。
- `require_first_limit=False`（默认）：不强制板块内率先涨停；设为 `True` 时非率先候选 `tradable=false`。

## 6. 股票池

- 默认全 A，剔除北交所与名称前缀 ST。
- 上限 `max_scan_universe=6000`。
- 流动性门槛：20 日均成交额 >= 3000 万元（可配置）。

## 7. 数据与 PIT

- 板块成员优先 `funnel_board_memberships`（`as_of_date <= as_of` 最新快照）；超过 `max_membership_age_days=7` 天标记 `degraded`。
- 缺失退回 `stock_block` 当前快照，返回 `basis=stock_block`、`pit=false`，页面必须展示“快照”。
- 股票池与 ST 过滤使用当前 `stock_list`/名称前缀；`as_of` 早于今天时写入 `pit_warnings`（幸存者偏差）。
- `stock_xdxr`（category=1）识别除权日并跳过该日涨跌停/收益；不可用时写入 `pit_warnings`。
- 前复权使用 `stock_day_qfq`；`qfq_snapshot.last_date > as_of` 时提示“可能包含未来锚点”，覆盖不足时退回原始价并标记 partial。
- 换手率/流通市值未采集；用成交额分位与量能放大代理。
- 概率只统计决策日之后已走完 horizon 的样本；样本不足时展示全样本基准，并在 `signal_stats` 保留原信号统计。

## 8. 参数

见 `QUANTAXIS/QAStrategy/dragon/parameters_v1.json`（`version=dragon_v2`）；`params_hash` 写入 run，便于复现。
参数校验：`board_kinds` 只能是 `concept/industry`，且不能为空；`top_hard_signals` 只能取已实现的硬信号名；`defense_position_scale` 必须在 (0,1]。
