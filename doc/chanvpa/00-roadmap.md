# ChanVPA 策略实现路线（V1.0）

> **状态：路线文档。Phase 0 与 Phase 1（B2 单股闭环 + 洞察四区块）已交付并通过
> 88 项单测与只读真实数据检查；Phase 2–6 未实现。**
> 已交付部分也只代表“可运行的研究工具”，不代表策略有效、已校准、可部署或可交易。
> 未列出的接口、页面、集合、调度均视为未实现。
>
> 文档版本：`roadmap-v1`（2026-11-17）
> 策略 ID：`chanvpa`；页面：`/strategies/chanvpa`；接口前缀：`/chanvpa/api/`
> 策略口径版本：待 Phase 0 冻结为 `chanvpa_score_v1`（权重 JSON + 哈希）

---

## 0. 使用方式

1. 本文是**实施索引**，不是实现。每次动手前按第 12 节挑一个阶段，先按 `AGENTS.md` 0.1 提交该阶段的只读分析报告与影响清单，获得明确确认后再编码。
2. 阶段之间不得跳步：B2 未通过 G3 门禁前，不进入 B3/B1 的默认启用；任何阶段门禁 FAIL 时，保留结果并记录结论，不得改阈值重跑同一批数据来“救”结论。
3. 本文中的数值分两类，必须区分：
   - **需求给定值**：来自用户策略文本（如 80 分门槛、RR ≥ 2、B2/B3 权重表）。
   - **工程假设值**（标注“假设”）：为可计算性设定的初值，未经过市场验证，不得写入任何对外文案宣称有效。

---

## 1. 结论摘要

**可行，且不需要重写缠论或 VPA。** 仓库里缠论（结构 + B1/B2/B3）和 VPA（逐根量价特征 + 事件）都已经是独立、可测试的模块，ChanVPA 的正确落点是**新增一个策略层**，把两者在同一份前复权序列、同一 `as_of` 时点上组合起来，再补一层“按笔/段聚合的量价质量指标”（现有 VPA 只到单根/多根事件，没有笔级别的回调质量）。

四个必须正视的既有事实：

0. **已确认信号会因窗口重算消失（2026-11-25 已处理）**：通过逐 bar 流式确认 +
   本地信号簿跨日保留；旧历史需按需回填。
1. **缠论现有回测的正收益有前视问题**。`QUANTAXIS/QAStrategy/chan/README.md:6-21` 明确记录：用窗口末端最终结构回测得到 +223%，改成逐日 as_of 重算后为 −4.80%。ChanVPA **必须**用逐日重算口径，禁止复用旧数字。
2. **VPA 的数据契约比缠论严得多**。VPA 要求 RAW/QFQ 逐日对齐、交易日历全覆盖、单位声明、事件版本齐全（`QUANTAXIS/QAData/vpa/validation.py:68-133`），不满足即 `unavailable`；缠论 loader 允许原始价且不做日历全覆盖校验（`QUANTAXIS/QAFetch/chan/loader.py:120-167`）。两者必须在 ChanVPA 内统一到**更严的那一套**。
3. **缠论结构的价格基准要明确改口径**。缠论页面默认 `adjust=raw`，VPA 必须 QFQ。ChanVPA 只能二选一，不能混用；本文决定：**结构与量价统一用 canonical QFQ**，并在结果与页面显式标注 `structure_price_basis=qfq`，与缠论页面的数字不可直接对比。
4. **VPA 的 `RunContext` 写死了 `strategy_id == "vpa"`**（`QUANTAXIS/QAStrategy/vpa/contracts.py:36`）。ChanVPA 不能直接复用该上下文，也不能改它（会动 VPA 契约），需要自建同形状的 `ChanVpaRunContext`。

**推荐起点：B2 单股闭环（Phase 1）→ B2 研究验证（Phase 2）→ 页面（Phase 3）**，B3、B1、全市场扫描、信号投递分别独立授权。

---

## 2. 现状核查（只读，含证据位置）

### 2.1 可直接复用（已实现、有测试）

| 能力 | 位置 | 复用方式 |
| --- | --- | --- |
| 缠论全量/增量结构 | `QUANTAXIS/QAIndicator/chan/engine.py:113`（`ChanEngine`）、`:126`（`analyze`） | 直接调用；不改参数、不改 `params_hash` |
| B1/B2/B3/S1/S2/S3 | `QUANTAXIS/QAIndicator/chan/signals.py:169`（`find_signals`）、`:44`（`Signal`） | 直接读取 `signal.type/dt/dt_confirm/price_trigger/price_invalidate/strength/evidence` |
| 结构确认（因果） | `QUANTAXIS/QAIndicator/chan/signals.py:146`（`confirm_by_breakout`） | 只认 `dt_confirm`，禁用 `signal.dt` 当交易时点 |
| 中枢/走势 | `QUANTAXIS/QAIndicator/chan/zs.py:36`、`trend.py:28` | 取 `zg/zd/level/seg_cnt`、`kind/zs_count` |
| 缠论评分 V2 框架 | `QUANTAXIS/QAStrategy/chan/score_v2.py:421/454/529`、`:38-41` | 只借鉴 `_pack` 的 completeness/grade 结构与硬过滤写法，**不复用其分数**（其权重与需求不同） |
| 逐日 as_of 重算 | `QUANTAXIS/QAStrategy/chan/stream.py:86`（`build_stream_results`） | 研究/回测的因果口径基线 |
| 撮合/费用/T+1 | `QUANTAXIS/QAStrategy/chan/backtest.py:83`、`kernel.py`、`costs.py`、`broker.py` | 回测复用同一撮合内核，避免第二套成交假设 |
| 绩效与统计 | `QUANTAXIS/QAStrategy/chan/metrics.py:292`（月块 bootstrap）、`:343`（Holm） | 研究验收统一口径 |
| VPA 逐根特征 | `QUANTAXIS/QAIndicator/vpa/features.py:18`（`calculate_features`） | 直接调用；基线严格取“此前窗口” |
| VPA 事件 | `QUANTAXIS/QAStrategy/vpa/rules.py:331`（`observe_events`） | 读取事件流，不重写判定 |
| VPA 严格输入 | `QUANTAXIS/QAFetch/vpa/inputs.py:214`（`MongoVPAInputs.load`） | 作为唯一数据入口（RAW+QFQ+日历+除权+单位证据） |
| VPA 数据校验 | `QUANTAXIS/QAData/vpa/validation.py:68`（`prepare_bars`） | 直接调用，产出 QFQ 帧（volume 已换成股） |
| 策略 HTTP 挂载 | `QUANTAXIS/QAWebServer/strategies/__init__.py:18`（`STRATEGIES`）、`strategies/vpa.py:25`（`mount`） | 新增 `chanvpa.py` 按同一模式挂载 |
| 策略页面骨架 | `frontend/src/views/strategies/README.md`、`frontend/src/app/router.ts`、`navigation.ts:3/88` | 新目录 + 路由 + 导航 |

### 2.2 必须新写（现有模块没有）

| 缺口 | 说明 | 归属 |
| --- | --- | --- |
| 同一序列上的结构/量价适配 | QFQ DataFrame → `RawBar` 列表，日期/价格/量一一对齐并校验 | `QAData/chanvpa/bars.py` |
| **笔/段级量价聚合** | 现有 VPA 只有单根与多根事件，没有“回调段均量 ÷ 上涨段均量”这类段落指标 | `QAIndicator/chanvpa/legs.py` |
| 三套评分模型 | 需求给的 100 分表，需落成可计算子项 | `QAIndicator/chanvpa/scoring.py` |
| 统一信号对象 | 需求 §7.3 的 22 个字段 | `QAStrategy/chanvpa/contracts.py` |
| 策略编排 | 取数→结构→候选→量价→评分→门槛→信号 | `QAStrategy/chanvpa/strategy.py` |
| 研究分组与分位 | A/B/C/D 组、VPA 五分位、MAE/MFE | `QAStrategy/chanvpa/research.py` |
| 洞察四区块 | 今日提醒/事件明细/单股资金回测/1-3-5-10-20 日概率 | `QAStrategy/chanvpa/insight.py` |
| 存储 | 运行、信号、后续表现、扫描摘要 | `QASU/chanvpa/repository.py` |
| HTTP 适配 | `/chanvpa/api/*` | `QAWebServer/strategies/chanvpa.py` + `QAWebServer/chanvpa/handlers.py` |
| 前端 | 页面、组件、API、导航、门户配置 | `frontend/src/views|components|api/strategies/chanvpa/` |

### 2.3 影响面定位（本设计**将要**触及的位置，均未改动）

**后端**

| 文件:行号 | 影响 |
| --- | --- |
| `QUANTAXIS/QAFetch/vpa/inputs.py:214` | 只读复用；不改 |
| `QUANTAXIS/QAData/vpa/validation.py:68` | 只读复用；不改 |
| `QUANTAXIS/QAIndicator/chan/engine.py:126` | 只读复用；不改 `ChanParams` |
| `QUANTAXIS/QAIndicator/vpa/features.py:18` | 只读复用；不改阈值 |
| `QUANTAXIS/QAWebServer/strategies/__init__.py:18` | 需把 `'chanvpa'` 加进 `STRATEGIES`（Phase 3） |
| `QUANTAXIS/QAWebServer/server.py:106-108` | **不改**：chan 路由保持原样 |
| `QUANTAXIS/QAWebServer/strategies/vpa.py:25` | 只作为 `mount` 模板参考，不改 |
| 新增 `QUANTAXIS/QAStrategy/chanvpa/**` 等 | 见第 3.1 节目录表 |

**前端**

| 文件:行号 | 影响 |
| --- | --- |
| `frontend/src/app/router.ts:19-21` | 新增 `/strategies/chanvpa` 路由（Phase 3） |
| `frontend/src/app/navigation.ts:3` | `StrategyId` 联合类型需加 `'chanvpa'`（Phase 3） |
| `frontend/src/app/navigation.ts:88` | `researchNav` 新增入口（Phase 3） |
| `frontend/vite.config.mjs`（`server.proxy`） | 新增 `'/chanvpa/api/'` 代理（Phase 3） |
| `run/start_portal.py:41-47`、`deploy/navigation/environments/*.json`、`deploy/navigation/nginx.conf.template` | 门户配置与 Nginx 需要新增 `chanvpa` 键与 location（Phase 3，属部署面，单独确认） |
| `tests/test_strategy_registry.py:24-27`、`tests/test_portal.py`、`tests/frontend/navigation.test.ts` | 断言会因新增策略而变化，须同步更新（Phase 3） |

**明确无影响**：`stock_day` / `stock_day_qfq` / `stock_day_qfq_canonical` / `stock_xdxr` / 交易日历集合只读；`vpa_*`、`chan_watchlist`、`chan_*` 业务集合不写；QIFI 账户、交易网关、调度任务均不触碰。

---

## 3. 总体设计

### 3.1 目录与职责（新增，按职责模块归属）

```
QUANTAXIS/
  QAFetch/chanvpa/
    README.md
    inputs.py        # 组合 MongoVPAInputs + 交易日历，产出 ChanVpaInput；不做结构/评分
  QAData/chanvpa/
    README.md
    bars.py          # QFQ 帧 → RawBar 列表；as_of 切片；日期/价格/量一致性校验
  QAIndicator/chanvpa/
    README.md
    legs.py          # 笔/段级量价聚合（回调段、上涨段、突破段、回踩段）
    context.py       # 趋势环境（日线 + 已完成周线）
    scoring.py       # B1/B2/B3 评分模型 + 门槛 + 等级
    params.py        # 权重/阈值参数对象 + 稳定哈希
    parameters_v1.json
  QAStrategy/chanvpa/
    README.md
    contracts.py     # ChanVpaRunContext / 输入输出数据类 / 状态枚举
    strategy.py      # 单标的编排入口 analyze()
    backtest.py      # 复用 chan 撮合内核的评分过滤回测
    research.py      # A/B/C/D 组、五分位、MAE/MFE
    insight.py       # 页面四区块数据
    scan.py          # 全市场扫描（Phase 5 才允许）
    signals.py       # 信号中心消息（Phase 5）
  QASU/chanvpa/
    README.md
    repository.py    # runs / signals / outcomes / scans
  QAWebServer/
    strategies/chanvpa.py
    chanvpa/README.md
    chanvpa/handlers.py
```

不建空目录：某阶段没有实际组件时，不提前创建对应包。

### 3.2 数据链路（单向，只读行情）

```
trading_calendar_* / stock_day / stock_day_qfq / stock_day_qfq_canonical / stock_xdxr
        │  MongoVPAInputs.load  (日历全覆盖 + RAW×adj 校验 + 单位 + 版本/可得时间)
        ▼
   StockInput(RAW, QFQ, Evidence, Adjustment)
        │  prepare_bars → QFQ DataFrame（volume=股）
        ├──────────────► calculate_features + observe_events  (VPA 逐根特征/事件)
        │
        └── bars.to_raw_bars ──► ChanEngine.analyze  (缠论结构/信号，价格=QFQ)
                                   │
                                   ▼
                       候选买点（B1/B2/B3，as_of 已确认）
                                   │
                     legs.py 段落量价聚合 + context.py 趋势
                                   │
                             scoring.py 三套模型
                                   │
                       硬门槛 → 分数/等级/失效价/RR
                                   │
                        contracts.ChanVpaSignal（22 字段）
                                   │
              QASU 保存（显式触发）→ HTTP → 页面四区块
```

### 3.3 口径决策（必须在 Phase 0 冻结）

| 项 | 决策 | 理由 / 边界 |
| --- | --- | --- |
| 价格基准 | `qfq`（canonical snapshot） | VPA 必须 QFQ；结构也统一到同一序列，避免“结构用原始价、量价用前复权”造成错位 |
| 结构基准声明 | 输出 `structure_price_basis="qfq"`，`snapshot_id` 必填 | 与缠论页面 `adjust=raw` 的数字不可互换 |
| 复权锚点 | 快照末日 = `as_of` 时因子为 1 | 由 `prepare_bars` 已强制 |
| 成交量单位 | 股（`shares`） | `prepare_bars:123-132` 已换算并校验均价落在 OHLC 内 |
| 时间边界 | `as_of` = 最后**已完整收盘**交易日；`decision_time ≥ as_of 15:00 Asia/Shanghai` | 复用 VPA `RunContext` 校验逻辑（自建实现，不改 vpa） |
| 结构确认 | 只认 `dt_confirm ≤ as_of` | 禁止使用 `signal.dt` 当交易时点 |
| 回测步长 | 验收用 `step=1`；`step>1` 仅探索，不得作为验收证据 | chan 前视事故的直接教训 |
| 数据窗口 | 单股默认 730 自然日（`analysis_window_days`，约 485 根），上限 2000 根；扫描默认 420 自然日 | 730 已由用户确认（2026-11-17）；数值须在界面展示并可调 |
| 最少根数 | 250 根（暂定，假设） | B1 需 ≥2 中枢；不足则 `unavailable` |

---

## 4. 契约定义

### 4.1 `ChanVpaRunContext`（新增，形状对齐 VPA，独立实现）

字段：`run_id, environment, strategy_id="chanvpa", code_version, as_of_date, decision_time, trading_dates, calendar_evidence`。

校验：`environment` 仅 `dev`；`strategy_id` 必须为 `chanvpa`；`decision_time` 不早于 `as_of` 15:00；`trading_dates` 升序去重且末位等于 `as_of`；`calendar_evidence.observed_through == as_of` 且 `available_at ≤ decision_time`。

> 注意：**不要**把 `QUANTAXIS/QAStrategy/vpa/contracts.py:36` 改成接受 `chanvpa`，那会把两个策略的口径耦合在一起。

### 4.2 输入对象 `ChanVpaInput`

包含：`security_id`、`name`（可缺）、`stock: StockInput`、`bars: pd.DataFrame`（`prepare_bars` 输出）、`source_meta: dict`（snapshot_id/kind、anchor、actions_version、coverage、missing_dates）。

任一必需证据缺失 → 抛 `InputUnavailable`，由调用方落 `status="unavailable"` + `reason`，**不降级成 raw**。

### 4.3 段落量价对象 `LegProfile`

对每一根笔（`BI`）计算，供评分引用：

```
leg_uid, direction, start_dt, end_dt, bars
volume_mean, volume_median, relative_volume_median   # 相对此前 20 根中位数
body_shrink_ratio                                   # 段末/段初实体中位数
spread_shrink_ratio
close_location_mean, lower_wick_max, upper_wick_max
new_low / new_high                                  # 相对前一同向笔
down_decay                                          # 跌幅或涨速的递减比例
vpa_events: [{kind, direction, observed_on, status}] # 端点内的 VPA 事件引用
```

`down_decay` 定义（假设）：同向连续两段，`abs(价格变化)/段内bar数` 的比值；`< 0.8` 记为衰减。

### 4.4 信号输出 `ChanVpaSignal`（对齐需求 §7.3）

```text
security_id, name, as_of_date, buy_type(B1/B2/B3), structure_state
prior_advance_pct, pullback_pct, pullback_volume_ratio
vpa_state{demand, supply, absorption, no_supply, no_demand}
score_parts{chan, vpa, trend, risk}      # 四组小计
score_total, grade(S/A/B/C/D)
entry_reference, stop_price, rr
valid_if[], invalid_if[]
meta{snapshot_id, params_hash, score_model_version, code_version, structure_price_basis,
      coverage, decision_time, completeness, data_gaps[]}
```

硬约束：

- `score_total = sum(可计算分项)`；`completeness < 0.70` → `grade=null`，不得显示为 A/B。
- `structure_state` 必须来自 `as_of` 当日结构；不得用“末段最终结构”回填。
- `data_gaps` 非空时页面必须可见，不能用 `-` 掩盖。

### 4.5 状态枚举（中文展示映射同时冻结）

| 内部值 | 中文 | 含义 |
| --- | --- | --- |
| `completed` | 已完成 | 结构与量价全部可算 |
| `partial` | 部分可用 | 结构可算，量价分项缺失（如周线不足、次级别缺失） |
| `degraded` | 降级 | 可用但证据较弱（如仅单支点边界、成交量口径受公司行为影响） |
| `unavailable` | 不可用 | 证据不足，不出结论 |
| `unsupported` | 不支持 | 请求的口径本策略不提供（如分钟级、做空） |
| `failed` | 失败 | 计算异常，已保留原因 |

---

## 5. VPA 语义 → 可计算定义（本策略新增的聚合层）

单根 VPA 事件由 `observe_events` 提供，但需求里的五类行为是**段落级**语义，必须显式定义，避免“看到放量就买入”。

| 需求概念 | 可计算定义（v1 假设） | 数据来源 |
| --- | --- | --- |
| 需求增强 Demand | 段内出现 `upward_price_volume_confirmation`；或该 bar 满足 `relative_volume ≥ 1.3` 且 `close_location ≥ 0.7` 且 `body_fraction ≥ 0.5` 且 `close > previous_close`（分档给分） | `features.py:18` + `rules.py:331` |
| 供应增强 Supply | `downward_price_volume_confirmation`，或 `relative_volume ≥ 1.3` 且 `close_location ≤ 0.3` 且 `body_fraction ≥ 0.5` 且 `close < previous_close` | 同上 |
| No Supply | 回调笔满足：`relative_volume_median ≤ 0.7`、段内无 Supply 事件、`body_shrink_ratio ≤ 0.9`、`down_decay < 0.8` | `legs.py` |
| No Demand | 上涨笔满足：`relative_volume_median ≤ 0.7` 且涨幅 `> 0`，或出现 `uptrend_volume_divergence` / `effort_without_progress` | `legs.py` + 事件 |
| Absorption | `absorption_strength` / `stopping_volume_bullish_candidate` 事件；或 `relative_volume ≥ 1.5` 且 `relative_body ≤ 0.7` 且 `close_location ≥ 0.5` 且未跌破段前低点 | 事件 + `legs.py` |

统一规则：

- 所有归一化基线取**此前**窗口（`calculate_features` 已是 trailing），不得包含当前 bar。
- 段落指标只用该段 `as_of` 之前已完成的 bar。
- 事件引用必须带 `observed_on` 与 `status`；`pending` 事件不能当作已确认证据。
- 单根放量、单根长下影、单日缩量**单独不构成任何买点分数**。

---

## 6. 三套评分模型（100 分制）

实现方式：`scoring.py` 中每个子项返回 `{score, max, status}`，`status ∈ available|partial|missing`；`completeness` 按 `available` 的满分占比计算。**缺失不加分、不补默认值。**

### 6.1 B1（底部反转，先不做默认启用）

| # | 子项 | 满分 | 计算定义（v1） |
| --- | --- | ---: | --- |
| 1 | 缠论底背驰结构 | 20 | 趋势 `kind=下跌` 且 `zs_count≥2`(8) + `B1` 已确认(6) + 最后下跌段力度小于前段(4) + `DIF` 背离(2) |
| 2 | 价格下跌效率降低 | 10 | 最后两段 `abs(变化)/bar 数` 递减(5) + 创新低但跌幅收窄(3) + 收盘脱离段低点 ≥3%(2) |
| 3 | 下跌成交量衰减 | 10 | `末段均量/前段均量 ≤0.8`(6) + 段内 `relative_volume` 中位数 ≤0.8(4) |
| 4 | 低位承接迹象 | 15 | Absorption 事件(5) + 长下影/锤头(4) + 放量不破前低(3) + `stopping_volume_bullish_candidate`(3) |
| 5 | 反弹需求增强 | 15 | 确认日或其后 1–3 根 Demand(8) + `close_location≥0.7`(4) + 突破前 3 根高点(3) |
| 6 | 大周期趋势环境 | 15 | 周线非下跌(5) + 120 日分位 ≤0.30(5) + `close > MA20`(5) |
| 7 | 风险收益比 | 15 | ≥3.0:15 / ≥2.5:13.5 / ≥2.0:10.5 / ≥1.5:7.5 / ≥1.0:3 |

### 6.2 B2（上涨趋势回调，第一阶段主攻）

| # | 子项 | 满分 | 计算定义（v1） |
| --- | --- | ---: | --- |
| 1 | 缠论 B2 结构确认 | 20 | `B2` 已确认(10) + 父级 B1 存在(4) + 回调笔完整且不破 B1 失效价(6) |
| 2 | 前期上涨结构质量 | 10 | 上涨笔 ≥2 段(4) + 首段涨幅 ≥3%(3) + 上涨段无 Supply 事件(3) |
| 3 | 回调成交量萎缩 | 15 | 比值 `<0.5`:15 / `0.5–0.7`:12 / `0.7–0.9`:7 / `≥0.9`:0 |
| 4 | 回调价格幅度合理 | 10 | 回撤 `<0.382`:10 / `0.382–0.5`:8 / `0.5–0.618`:5 / `>0.618`:2；回撤基准为**前期上涨段区间**（B1 低点→回调前高点），缺失时才退回最后一笔（斐波那契仅辅助，不作结构条件） |
| 5 | 回调期间卖压减弱 | 10 | No Supply(4) + 无 Supply 事件(3) + 实体收缩(3) |
| 6 | 重新出现需求增强 | 20 | Demand 事件(8) + `close_location≥0.7`(4) + 量 ≥ 5 日均量(4) + 突破短期反弹阻力(4) |
| 7 | 大周期趋势环境 | 5 | 周线非下跌(3) + `close > MA20`(2) |
| 8 | 风险收益比 | 10 | ≥3:10 / ≥2.5:9 / ≥2:7 / ≥1.5:5 / ≥1:2 |

### 6.3 B3（中枢突破，第三阶段）

| # | 子项 | 满分 | 计算定义（v1） |
| --- | --- | ---: | --- |
| 1 | 缠论中枢结构 | 15 | 中枢存在(6) + `zg>zd>0`(4) + 级别=1(2) + `seg_cnt≥3`(3) |
| 2 | 有效突破确认 | 15 | `close>zg`(6) + `close≥zg×1.005`(5) + 突破后未回到中枢(4) |
| 3 | 突破成交量质量 | 15 | 突破段 `relative_volume` 中位数 ≥1.3(8) + 无 `false_breakout_up`(7) |
| 4 | 突破 K 线收盘位置 | 10 | 突破 bar `close_location≥0.7`(6) + `body_fraction≥0.5`(4) |
| 5 | 回踩成交量萎缩 | 15 | 回踩段均量比 `<0.5`:15 / `0.5–0.7`:12 / `0.7–0.9`:7 / `≥0.9`:0 |
| 6 | 回踩不重新进入中枢 | 10 | 回踩最低价 `≥ zg×0.995`(6) + `> zd`(4) |
| 7 | 二次需求增强 | 10 | 回踩后 Demand(6) + 突破前 5 根高点(4) |
| 8 | 风险收益比 | 10 | 同 B2 分档 |

### 6.4 等级与门槛

| 分数 | 等级 | 处理 |
| ---: | --- | --- |
| 90–100 | S | 最高优先级（仍需硬门槛全过） |
| 80–89 | A | 可考虑交易 |
| 70–79 | B | 只观察 |
| 60–69 | C | 不交易 |
| <60 | D | 排除 |

- `completeness < 0.70` → `grade = null`（与 `score_v2.py:39` 一致）。
- 分数不能替代结构成立：结构不成立时 `hard_gate.passed=false`，分数仅供诊断。

---

## 7. 硬门槛与失效条件

### 7.1 硬门槛（全部满足才算“可执行信号”）

| 买点 | 门槛 |
| --- | --- |
| 通用 | `as_of` 结构成立且 `dt_confirm ≤ as_of`；`completeness ≥ 0.70`；`RR ≥ 2.0`（需求 8.4） |
| B1 | `close > price_invalidate`；最近 3 根中 Supply 事件 ≤1；**不得**在持续放量下跌中出信号 |
| B2 | 回调低点 > 父级关键低点（`price_invalidate`）；回调量比 <0.9；存在已确认 Demand；无连续 Supply |
| B3 | 回踩未重新有效进入中枢（`low ≥ zg×0.995`）；突破段有量且无 `false_breakout_up`；回踩量比 <0.9 |

### 7.2 失效条件（写入信号的 `invalid_if`，并用于跟踪）

- 结构低点/二买回调低点被收盘有效跌破；
- 连续放量下跌（B1/B2）；
- 反弹无需求（缩量上涨且未突破短期阻力）；
- 背驰失效（价格新低且力度放大）；
- B3 重新进入中枢；
- RR 跌破初始门槛。

### 7.3 RR 定义（必须固定，不得事后调整）

- `risk = entry_reference - stop_price`（`stop_price` 默认 `price_invalidate`，可选 `- k×ATR`，`k` 参数化，默认 0）。
- `reward = target - entry_reference`：
  - B1：最近中枢 `zg`；
  - B2：前期上涨段高点，若不可得则 120 日高点；
  - B3：`zg + (zg - zd)`，若不可得则 120 日高点。
- 目标价与 `k` 一旦写入 `parameters_v1.json` 并登记试验，后续不得因结果不好而修改；修改必须新版本号 + 新试验记录。

---

## 8. 执行与风控（研究近似必须标注）

- 入场：信号确认日收盘后确认，**次一交易日开盘**尝试成交（与 chan `backtest.py:83` 一致）。
- T+1、整手 100 股、涨停不买、跌停不卖、停牌跳过、费用复用 `costs.py`。
- 退出优先级：结构失效价 → 移动止盈/止损 → 反向卖点。
- 账户：单标的回测用现有 `broker.py`；组合层用 `portfolio.py`（Phase 4 之后）。
- 明确标注为研究近似：未建模盘中成交、未建模盘口队列、未建模公司行为对持仓的结算（与 VPA README 的边界一致）。
- **不接交易网关、不下单、不初始化实盘账户。**

---

## 9. 研究设计（决定“VPA 是否真有增量”）

### 9.1 阶段顺序（严格遵守）

1. B2：建立完整模型；
2. B2：量价评分优化（分组/分位）；
3. B3；
4. B1；
5. 三者统一排序与扫描。

### 9.2 B2 四组对照（需求 9.2）

| 组 | 条件 |
| --- | --- |
| A | 仅缠论 B2 |
| B | B2 + 回调缩量（量比 <0.7） |
| C | B2 + 回调缩量 + 需求增强 |
| D | B2 + 完整 VPA + 趋势过滤 |

指标：期望收益、胜率、盈亏比、最大回撤、MAE、MFE、平均持有天数、样本量。

### 9.3 评分分层（需求 9.3）

按 VPA 部分得分（0–20/20–40/40–60/60–80/80–100）分组，检验：

- 分数越高，未来 5/10/20 日收益是否单调改善；
- 分数越高，MAE 是否更小；
- 若高分组无优势 → 记录“VPA 未显示增量价值”，**不得**把 VPA 分数作为默认过滤器。

### 9.4 统计与防数据窥探（沿用 chan 的既有标准）

- 主指标用**组合层日超额**（策略 − 同池等权基准），不用“每腿均值”。
- 区间：月份块 bootstrap 2000 次；多假设 Holm 校正（`metrics.py:292/343`）。
- **预注册**：任何阈值/目标价/过滤开关在查看结果前写入 `doc/chanvpa/cases/trials.jsonl` 并封存。
- **样本外封存窗口**：与 chan 一致的 ≥2025-11-14 区间，只在最后跑一次。
- 逐日 as_of 重算（`step=1`）为唯一验收口径；最终结构回测只能用于方法学对照。
- 报告必须同时给：样本量、区间、基准、显著性、FAIL 结论。

### 9.5 必须回答的五个问题（需求 11）

1. 什么样的 B2 结构质量最高？
2. 什么样的回调量比最健康？
3. 什么样的需求增强最可靠？
4. VPA 评分能否提高 B2 未来收益期望？
5. 哪种量价组合能降低最大不利波动（MAE）？

---

## 10. HTTP 契约（Phase 3）

前缀 `/chanvpa/api/`，全部经 `QAWebServer/strategies/chanvpa.py::mount(database)` 挂到主后端 18089，不新开端口。

| 方法 路径 | 用途 | 读写 |
| --- | --- | --- |
| `GET /chanvpa/api/defaults` | 默认证券/窗口/参数版本 | 只读 |
| `GET /chanvpa/api/securities?query=` | 证券检索（limit 1–100） | 只读 |
| `POST /chanvpa/api/preflight` | 数据/日历/单位/结构就绪检查，返回逐项证据 | 只读 |
| `POST /chanvpa/api/chart` | K 线 + 缠论叠加 + VPA 事件标记 | 只读 |
| `POST /chanvpa/api/analyze` | 单标的完整分析 + 评分 + 信号 | 只读（不落库） |
| `POST /chanvpa/api/runs` | 显式保存一次分析/回测 | **写** |
| `GET /chanvpa/api/runs` / `runs/{id}` | 运行列表/详情 | 只读 |
| `GET /chanvpa/api/insight?security=&as_of=` | 四区块数据 | 只读 |
| `POST /chanvpa/api/scan`（Phase 5） | 全市场扫描 | **写** |

约束：请求体 ≤2MB、分页 1–500、查询 15s 超时、计算线程池 ≤2、提交不等于完成、`request_id` 幂等；`scope=all` 由服务端解析，禁止前端把全市场代码塞进请求体。

---

## 11. 存储（Phase 3 起，dev）

新增集合（**不写** `vpa_*` / `chan_*`）：

| 集合 | 关键字段 | 唯一索引 |
| --- | --- | --- |
| `chanvpa_runs` | environment, run_id, status, strategy_id, code_version, params_hash, score_model_version, snapshot_id, date_window, counts, created_at/finished_at | `(environment, run_id)`；`(environment, created_at desc)` |
| `chanvpa_signals` | environment, run_id, security_id, as_of_date, signal_uid, buy_type, score_total, grade, parts, hard_gate, entry_reference, stop_price, rr, vpa_state, completeness, data_gaps | `(environment, run_id, signal_uid)` |
| `chanvpa_signal_outcomes` | environment, signal_uid, horizon(1/3/5/10/20), fwd_return, mfe, mae, computed_at, status | `(environment, signal_uid, horizon)` |
| `chanvpa_daily_scans` | environment, security_id, as_of_date, buy_types, best_score, grade, status, reason, close | `(environment, security_id, as_of_date)` |
| `chanvpa_scan_runs` | environment, run_id, as_of_date, total, succeeded, partial, unavailable, failed | `(environment, run_id)` |

索引创建只在 `initialize()` 显式调用时发生，且必须获得授权（import 不得隐式建索引）。

---

## 12. 分阶段实施路线

> 每阶段都以“只读分析报告 → 确认 → 编码 → 测试 → 浏览器验收 → 交付说明”闭环。阶段内发现范围扩大（新增字段/集合/接口/依赖）必须暂停重新确认。

### Phase 0：契约、口径与骨架（0.5–1 天）

> **状态：已交付（2026-11-17）。** 50 项单测通过（参数 20 / 序列 19 / 上下文 11），
> 并有 10 只真实证券的只读验收（`completed=8`、`unavailable=2`、`failed=0`）。
> 交付内容与实测结果见 [`README.md`](README.md) 与 [`01-spec-v1.md`](01-spec-v1.md)。

**目标**：把第 3.3 / 4 / 5 节的口径固化成代码可校验的契约，不产出任何信号。

交付：

- `doc/chanvpa/README.md`（索引）、`doc/chanvpa/01-spec-v1.md`（口径细化）
- `QAIndicator/chanvpa/params.py` + `parameters_v1.json`（权重/阈值/版本 + 哈希）
- `QAData/chanvpa/bars.py`（QFQ→RawBar，含日期/价格/量一致性断言）
- 各职责目录 `README.md` 骨架
- 单测：`tests/QAData/chanvpa/test_bars.py`、`tests/QAIndicator/chanvpa/test_params.py`

验收：

- 同一输入两次 `params_hash` 一致；浮点噪声不改变哈希。
- QFQ→RawBar 后 OHLC 逐日等于 DataFrame；`volume` 单位=股；`dt` 单调。
- 十只抽样证券：`completed/partial/unavailable` 逐条给出原因，**无静默回退 raw**。

禁止：任何评分、任何页面、任何集合写入。

回退：删除新增目录/文件即可，无共享模块改动。

---

### Phase 1：B2 单股闭环（2–3 天）

> **状态：已交付（2026-11-17）。** 笔级量价、趋势环境、B2 评分、信号对象、只读 CLI 与
> **洞察四区块**（今日提醒 / 事件明细 / 单股资金回测 / 1-3-5-10-20 日概率）均已完成；
> 88 项单测通过（含 Phase 0 的 53 项）。
>
> 真实样本验收**未达“5 只有信号”**：730 天窗口下 10 只抽样中仅 `SZ:000858`、`SH:601318`
> 有已确认 B2，均未通过硬门槛（需求未出现 / RR 不足），可执行信号为 0，因此资金回测
> 显式返回 `unavailable`（不伪造收益曲线）。这符合“结构不成立不买”的预期，但样本量
> 不足以评价评分分布，需在 Phase 2 扩样本。

**目标**：单只证券、单日 `as_of`，产出完整 B2 信号对象 + 评分明细。

交付：

- `QAIndicator/chanvpa/legs.py`、`context.py`、`scoring.py`（只实现 B2）
- `QAStrategy/chanvpa/contracts.py`、`strategy.py`（`analyze()`）
- `QAStrategy/chanvpa/insight.py`（事件/提醒/单股回测/1-3-5-10-20 概率，复用 chan insight 口径）
- CLI/脚本：`run/analyze_chanvpa.py --security SH:600000 --as-of ... --window-days 730 --no-write`
  （默认窗口读 `analysis_window_days`，输出实际覆盖区间与根数）
- 测试：`tests/QAIndicator/chanvpa/test_legs.py`、`test_scoring_b2.py`；`tests/QAStrategy/chanvpa/test_strategy_b2.py`、`test_insight.py`

验收（用真实只读数据，至少 5 只有信号 + 5 只无信号）：

- B2 硬门槛：结构不成立时分数再高也不出可执行信号（构造用例覆盖）。
- 缺失分项 → `missing`，`completeness` 下降，低于 0.70 时 `grade=null`。
- 同输入两次结果完全一致（除时间戳）；`as_of` 提前一天，不得出现该日之后的信息。
- `dt_confirm > as_of` 的信号不得出现在输出里。
- 明确 `structure_price_basis=qfq` 与 `snapshot_id`。
- 窗口：默认 730 自然日；输出 `analysis_window_days`、实际首末日期与根数；改窗口必须改变 `params_hash`。

禁止：写库、接页面、跑全市场、改 chan/vpa 任何阈值。

回退：脚本与策略层文件独立，删除即可；期间不写业务集合。

---

### Phase 2：B2 研究验证（3–5 天）

**目标**：回答“VPA 是否给 B2 带来增量”。

交付：

- `QAStrategy/chanvpa/research.py`（A/B/C/D 组、五分位、MAE/MFE）
- `doc/chanvpa/cases/trials.jsonl`（预注册）
- 脚本：`doc/chanvpa/cases/run_b2_groups.py`、`run_b2_quantiles.py`（只读库，写本地报告）
- 报告：`doc/chanvpa/cases/b2_groups_<date>.md`

验收：

- 100 只以上样本、`step=1` 逐日重算；给出每组样本量/期望/胜率/盈亏比/MDD/MAE/MFE。
- 月份块 bootstrap + Holm；结论必须写“通过 / 未通过 / 样本不足”。
- 预注册文件在跑之前提交，事后修改要留痕。

**门禁 G3**：D 组相对 A 组的日超额改善，在 Holm 校正后仍显著，且样本量达标；否则结论为“VPA 未证明增量”，B2 默认只输出缠论结构分，VPA 分仅展示。

禁止：在同一 OOS 数据上反复调阈值；挑有利区间。

---

### Phase 3：页面与接口（2–3 天）

> **状态：已交付（2026-11-19）。** `GET /chanvpa/api/defaults`、`POST /chanvpa/api/analyze`、
> 页面 `#/strategies/chanvpa`、四区块组件与导航入口均已落地；后端 16 项、前端 264 项测试与
> 构建通过，并在重启 dev 后端后完成**真实数据浏览器验收**（接口 200、console error 0）。
> 图表叠加（D2）已交付：复用共享 `KlineChart` 的 `chan` 图层与 `default-chan` 默认值，
> 后端只做字段裁剪；未复制绘图逻辑。
>
> 2026-11-22 补强：四区块上移至图表上方；条件样本不足时展示全样本基准率并标注降级；
> 新增“当前建议概率”（买入/卖出/持平）；回测在无可执行信号时回退结构口径；
> 页面记忆上次证券与窗口（与 VPA/缠论一致）。

**目标**：页面可用，四区块齐全。

后端交付：`QAWebServer/chanvpa/handlers.py`、`strategies/chanvpa.py`、`QASU/chanvpa/repository.py`；`STRATEGIES` 注册。

前端交付：

```
frontend/src/views/strategies/chanvpa/{README.md, ChanVpaView.vue, ChanVpaSignalView.vue}
frontend/src/components/strategies/chanvpa/{ChanVpaChart.vue, ChanVpaInsightPanels.vue, ScoreBreakdown.vue}
frontend/src/api/strategies/chanvpa/index.ts
```

同步：`router.ts`、`navigation.ts`、`vite.config.mjs` 代理、`run/start_portal.py`、`deploy/navigation/*`（部署面单独确认）。

验收：

1. 四区块（今日事件提醒、事件明细、单股资金回测、1/3/5/10/20 日概率）全部存在，概率显示样本量/基准口径/验证状态；缺失显示原因，不显示 0% 假概率。
2. 状态：loading/empty/error/partial/unavailable 分离；`unavailable` 原样可见。
3. 证券代码一律用 `SecurityTag`（名称+代码），不得裸代码。
4. 枚举中文映射（S/A/B/C/D、completed/unavailable、B1/B2/B3）。
5. **窗口可见可调**：页面固定展示 `analysis_window_days`（默认 730）与实际覆盖区间/根数；
   `/chanvpa/api/defaults` 返回当前值、`params_hash` 与可选预设，修改后重新分析必须回显新值。
6. **窗口调整建议**：界面随数值给出“365 根数不足 / 730 默认 / 1095 长中枢 / 1825+ 长历史研究”
   的说明与代价，禁止只给输入框不给解释。
7. `npm run build` + `npm test` 通过。
8. Playwright 实际打开页面，核对 DOM/网络/console，保存截图。

已知需要单独决策的项：

- **图表组件**：前端规范禁止跨策略复用组件，也禁止复制绘图逻辑。建议把纯几何函数（`chanZones.ts`、`replayClip.ts`）提取到 `shared/utils/` 并让 chan 侧改为 re-export（零行为变化），再在 chanvpa 侧复用。此提取需要单独报告并确认。
- 门户/Nginx 新增 `/chanvpa/api/` location 与 `chanvpa_upstream` 键，属于部署配置变更，需单独授权；否则页面在 Nginx 下不可用。

---

### Phase 4：B3（2–3 天）

按第 6.3 节实现，复用 Phase 1 的 legs/context/scoring 框架；新增 `spec` 与测试；研究脚本沿用 Phase 2 结构。门禁同 G3（B3 组对照）。

### Phase 5：B1（3–4 天）

按第 6.1 节实现。B1 左侧风险最高，**默认不产出可执行信号**，先只输出研究与观察；需要单独确认后才允许进入可执行集合。

### Phase 6：统一排序、扫描与信号（独立批次）

> **2026-11-23 部分提前交付**：沪市 B2 上涨概率榜（两阶段扫描 + 本地缓存 + warming +
> 前端卡片）。只做 B2、只读、不写库、不注册调度；详见 [`03-rank.md`](03-rank.md)。

- 跨买点排序：结构确认日优先，其次分数、RR、趋势；不得只按总分排。
- 全市场扫描：`scope=all` 服务端解析，写 `chanvpa_daily_scans`；`production_eligible=false`。
- 信号中心：只读已保存扫描结果，落后于最后交易日时标 `degraded`；不重跑扫描、不补造。
- 调度：需单独报告并确认（是否启用、与 VPA 扫描互斥、`jobs_dev` 去重）。

---

## 13. 测试清单

### 13.1 后端

```bash
# 纯计算（无 MongoDB）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover \
    -s tests/QAIndicator/chanvpa -t . -v

# 数据适配（用测试桩，不连库）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
    tests.QAData.chanvpa.test_bars -v

# 策略层（注入假输入，不写库）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover \
    -s tests/QAStrategy/chanvpa -t . -v
```

必须覆盖：正常/异常/空数据/边界、`as_of` 前视、`dt_confirm` 门槛、缺失分项、completeness、等级边界（79/80/89/90）、RR 分档边界、硬门槛否决、幂等（同输入同输出）、单位与日期、`unavailable` 传递。

### 13.2 前端

```bash
npm --prefix frontend test
npm --prefix frontend run build
```

新增：`tests/frontend/chanvpa-view.test.ts`、`chanvpa-scoring.test.ts`、`chanvpa-navigation.test.ts`。

### 13.3 浏览器（每次编码完成必做）

`http://127.0.0.1:19091/#/strategies/chanvpa`：切换证券 → 查看评分明细 → 展开四区块 → 制造空态/错误态 → 核对网络响应与 console，保存截图。

### 13.4 浏览器不可用时

必须明确写“未做浏览器验收”，用真实 HTTP 响应与命令输出补充证据，不得以构建或单测替代。

---

## 14. 验收门禁（G0–G5）

| 门禁 | 内容 | 判定 |
| --- | --- | --- |
| G0 数据口径 | 抽样 100 只，逐条状态与原因；无静默 raw 回退；QFQ/RAW 因子一致 | 全部有据可查 |
| G1 因果性 | 逐日 `as_of` 重算，已确认信号不得消失；`uid` 稳定 | 消失数 = 0 |
| G2 可复现 | 同输入同参数 → 同分数/等级/哈希；分数可由分项复算 | 完全一致 |
| G3 增量价值 | A/B/C/D 组 + 五分位，组合日超额 + Holm | 明确通过或 FAIL |
| G4 回测真实性 | 次日开盘、T+1、费用、涨跌停；台账对账通过 | 对账 0 差异 |
| G5 页面 | 四区块、状态分支、中文映射、浏览器证据 | 全部可见且真实 |

任一门禁 FAIL：保留证据，写清结论，**不得**通过改阈值重跑同一数据来通过。

---

## 15. 风险与未决事项

### 15.1 风险

| 风险 | 影响 | 处理 |
| --- | --- | --- |
| 前视偏差 | 结果虚高（chan 已发生 −223%→−4.8% 的反转） | 强制 step=1 重算 + G1 门禁 |
| 结构价格基准改变 | 与缠论页面数字不一致 | 显式标注 + 不跨页面比较 |
| VPA 严格日历导致大量 `unavailable`（实测 1000/5579） | 可用样本变少 | 如实展示；研究样本量单独评估 |
| 阈值过拟合 | “好看”但无统计优势 | 预注册 + 封存 OOS + Holm |
| 评分主观性 | 分数看似精确 | 每项可追溯到可计算定义与分项 |
| 存储/接口新增 | 共享 dev 库变更 | 仅新集合、显式初始化、单独授权 |

### 15.2 未决事项（需你确认）

| 编号 | 问题 | 建议默认 |
| --- | --- | --- |
| D1 | 停牌/缺口导致 VPA 输入不可用时，是否允许“结构可算但量价不可用”的 `partial` 输出？ | 允许 `partial`，但不得进入可执行集合 |
| D2 | 图表组件：提取 chan 纯几何函数到 `shared/`，还是 chanvpa 自建叠加层？ | **已定：复用 `shared/components/chanOverlay` 与 `KlineChart` 现有 `chan` 图层，不搬家、不复制** |
| D3 | 第一阶段窗口：单股 730 天还是 2000 根？ | **已定：730 自然日（2026-11-17 用户确认）**；作为 `analysis_window_days` 参与哈希，界面展示并可调，需给调整建议 |
| D4 | B1 是否允许进入可执行集合？ | 默认否，只研究 |
| D5 | 是否接入信号中心/调度？ | Phase 6 单独确认 |
| D6 | 是否把 VPA 分数作为默认过滤器？ | 只有 G3 通过才允许；否则仅展示 |

---

## 16. 明确不做

- 不修改 `QAIndicator/chan` 的判定逻辑、`ChanParams` 与 `params_hash`。
- 不修改 VPA 的 book 参数、事件语义与阈值。
- 不复制第二套撮合/费用/T+1 实现。
- 不用 RAW 替代 QFQ，不用最终结构回填历史，不补造缺失数据。
- 不在 Handler 里堆策略计算与数据访问。
- 不新建前端工程、不改 `frontend/dist`、不新增端口或独立进程。
- 不接交易网关、不下单、不初始化实盘账户。
- 不在未授权情况下创建集合/索引/调度任务。
- 不基于旧缠论回测数字宣称策略有效。

---

## 17. 交付与回退

- 每个阶段交付必须区分：**已实现 / 已验证 / 未验证 / 阻塞**，附实际命令、原文证据、截图位置。
- 报告与结论不得跨阶段复用（Phase 1 的“可运行”不等于 Phase 2 的“有增量价值”）。
- 回退：各阶段代码独立成包，未改动共享模块时可整目录删除；涉及 `shared/` 提取或门户配置时，按对应批次单独评估回退，不回退或删除已产生的证据与本地报告。
- 本文件本身不构成任何实现授权、部署授权或交易授权。
