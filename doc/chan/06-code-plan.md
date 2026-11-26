# 缠论代码实现路线（v1）— 基于多 Agent 审查结论

| 项 | 值 |
|---|---|
| 生成 | 2026-11-15 |
| 依据 | 多 Agent 独立评审（理论/工程/统计）+ 源码复核 |
| 上游文档 | `05-roadmap.md`、`01-spec-v0.1.md`、`03-decisions.md` |
| 目标 | 先让"结论可信"，再让"信号正确"，最后才是"收益与体验" |

---

## 0. 总原则与波次

1. **顺序不可颠倒**：PIT 审计 → 结构存续偏差 → B1/级别 → 统计口径 → 评分/执行 → 工程债。
2. 每一批必须给出：改动文件:行号、接口契约、单测、验收命令、回退方式。
3. 任何改变信号集/uid 的批次，单独公告并重跑基线（C-12.3）。
4. 默认关闭的新规则一律走 `params` 开关；验证通过后再改默认值。

```text
Wave 0  UI 真实性（不碰计算）        ← 立刻可做
Wave 1  PIT 审计（只读）              ← 决定后续一切
Wave 2  结构存续偏差修复（回测引擎）
Wave 3  B1 重构 + ZS.level 修复（信号定义）
Wave 4  统计口径重做（组合层/预登记）
Wave 5  评分模型与资金分配
Wave 6  工程债（重复内核/params_hash/缓存/台账/时区）
```

---

## Wave 0 · UI 真实性（0.5–1 天，不改计算）

### 0.1 warming 不再显示为"无信号"

- 文件：`frontend/src/components/strategies/chan/SignalRankCard.vue:69-72`
- 改法：新增 `warming` 态（`rank.meta.cache === 'warming'`），空态文案只在 `status==='available'` 且无 items 时出现；
- 自动重试：`ChanView.vue:156-167` 加 3 次退避（5s/15s/40s），与 `hot` 一致；
- 单测：新增 `tests/frontend/chan-signal-rank.test.ts`，覆盖 warming/empty/error 三态。

### 0.2 回放期间 alerts / backtest 必须 PIT

- 文件：`frontend/src/views/strategies/chan/ChanView.vue:366-383`
- 改法：回放模式下
  - `alerts`：置空并显示"回放中不展示实时提醒"（或后端按 `as_of` 截断，见 0.2b）；
  - `backtest`：改为"回放中不展示"或按 `as_of` 截断净值与成交。
- 0.2b（可选，后端）：`insight.build_insight(as_of=...)` 已截断 bars，只需在返回前把 `alerts/backtest` 也按 `bars[-1].dt` 过滤——当前 `build_alerts` 依赖 `last_dt`，只需确认其不读取截断后的未来（现有实现已用 `bars[-1]`，回放时即游标）。
- 验收：Playwright 把游标拖到 2024-03，断言页面不出现 2026 的提醒与完整净值。

### 0.3 榜单口径一致

- 文件：`SignalRankCard.vue:23-36`、`board.py:232`、`rank.py:10`
- 改法（二选一，建议 A）：
  - A：标题与副标题改为"综合评分"，页签计数改为"当前返回列表内计数"；
  - B：排序改回 `up_probability`。
- 另外：`counts` 取 `meta.boards`（全候选）与 `items`（限 100）不一致 → `meta` 增加 `boards_returned`。

### 0.4 缓存键加 as_of、失败不缓存、无界缓存

- 文件：`QAWebServer/chan/rank.py:60`、`hot.py:63`、`replay_cache.py:54`
- 改法：
  - 扫描前先取 `as_of = loader.latest_complete_trade_date()`，作为 key 第一项；
  - `hot.py` 只缓存 `available/degraded`；
  - 三个缓存加 `max_entries`（默认 128）+ 命中时 `move_to_end` + 超限淘汰最旧。

### 0.5 调度时区

- 文件：`QASU/chan/paper_schedule.py:149-162`
- 改法：`CronTrigger(..., timezone="Asia/Shanghai")`；加 `coalesce=True, max_instances=1, misfire_grace_time=1800`。

---

## Wave 1 · PIT 审计（✅ 已完成 2026-11-15）

**目的**：证明或否证"交易链路无前视"，这是所有收益结论的前提。

### 1.1 新增审计脚本

- 文件：`doc/chan/cases/run_pit_audit.py`（新）
- 做法：

```python
symbols = 30 只主池
for as_of in 每 20 根取一个（约 60–80 个时点，覆盖 2021/2024/2026）:
    full = analyze(bars)                     # 全序列
    snap = analyze(bars[:as_of+1])            # 物理截断
    sig_full = {(s.type, s.dt, s.dt_confirm) for s in full.signals
                if s.dt_confirm and s.dt_confirm <= bars[as_of].dt}
    sig_snap = {(s.type, s.dt, s.dt_confirm) for s in snap.signals}
    diff = sig_full ^ sig_snap
```

- 输出：`doc/chan/cases/pit_audit_YYYYMMDD.{json,md}`
  - `per_symbol`: 差异条数、差异明细（type/dt/dt_confirm/中枢 uid）；
  - `summary`: 差异率、按类型分布、最坏样本。

### 1.2 验收

- 差异率必须为 **0**；
- 若不为 0：按差异明细定位到 `signals.py` 的 `segments[i-2]`/`zs_before`/`confirm_by_breakout`，登记为 Wave 2 的输入。

### 1.3 单测

- `tests/QAStrategy/chan/test_pit.py`：用固定夹具断言"全序列 vs 截断"信号集相等（小样本、快）。

---

## Wave 2 · 结构存续偏差修复（✅ 2026-11-15 完成：信号簿 + QA_PERSISTENCE 接入 + 全池复跑）

**问题**：回测用窗口末端结构，导致 41% 信号消失、且消失的多数是亏损单。

### 2.1 新增 `QAStrategy/chan/stream.py`

```python
@dataclass
class SignalBook:
    """按日摄入分析快照，只增不减地维护“曾经确认过”的信号。"""
    def ingest(self, day: date, result: ChanResult) -> list[Signal]: ...
    def confirmed(self, day: date) -> list[Signal]: ...
```

- 规则：信号在 `dt_confirm` 当日进入书；后续结构改写**不移除**，只标记 `superseded=True`；
- 台账输出两条：`active`（最终结构仍有）与 `superseded`（被结构改写覆盖）。

### 2.2 回测接入

- `QAStrategy/chan/portfolio.py:194-199`：`signals` 映射改为由 `SignalBook` 提供；
- 新增参数 `persistence_mode: "final" | "incremental"`，默认 `final`（兼容），新默认在验收后切换；
- `run_robustness.py` / `run_walkforward*.py` 同步。

### 2.3 验收与指标

- 每个回测报告新增：`superseded_signals`、`superseded_loss_ratio`；
- 对比 `final` vs `incremental` 的收益/回撤/胜率，差异写入 `doc/chan/cases/`；
- 单测：构造"信号出现后被结构改写"的夹具，断言 `incremental` 保留该笔交易。

---

## Wave 3 · B1 重构 + ZS.level 修复（✅ 2026-11-15 完成，默认关闭）

### 3.1 `ZS.level` 修正

- 文件：`QAIndicator/chan/zs.py:196-213`
- 改法：删除 `cur.level = prev.level + 1` 的链式自增；仅在满足第 20 课中心定理二时生成**新的高级别中枢对象**：
  - 条件：`cur.zd > prev.zg`（上移）或 `cur.zg < prev.zd`（下移），且 `cur.gg >= prev.dd`（下移时相反）——即第 20 课"后中枢完全在前中枢之外且波动区间相交"；
  - 本级别中枢 `level` 保持不变；
- 影响：`b1_min_zs`、`trend.level`、前端展示、共振全部恢复语义；`params_hash` 升版。

### 3.2 B1 改为"先趋势、后背驰"

- 文件：`QAIndicator/chan/signals.py:250-320`
- 新增 `ChanParams.b1_mode: "loose" | "strict"`（默认 `loose` 保持现状，验证后切 `strict`）：
  - `strict` 前置：
    1. `trend = classify_trends(zs_list)`，要求 `c` 所属 `Trend.kind == "下跌"` 且 `Trend.zs_count >= 2`；
    2. `b` 必须是**离开 A 中枢**的那一段，`c` 必须是**离开 B 中枢**的那一段（用 `zs.end_index` 对齐，禁止落在中枢内部）；
    3. `c` 至少包含对 B 的一个第三类卖点（第 37 课）；
  - 不满足 → 归为盘整背驰，输出新类型 `P1`（不再写 `B1`）；
- 强度：`P1` 固定 `strength<=0.3`；`B1` 用 `signal_weights` 计算（替换硬编码 0.4/0.6）。

### 3.3 验收

- 单测：构造"真趋势背驰"与"盘整背驰"两组夹具，断言类型分别为 `B1` / `P1`；
- 审计脚本：`run_pit_audit.py` 重跑，差异仍为 0；
- 基线：重跑 30 只 + 232 只，产出对比报告（预期 B1 数量下降一个量级）。

### 3.4 回退

- `b1_mode` 参数一键切回 `loose`；`P1` 类型在前端/榜单需先加映射（买入榜默认不收 P1）。

---

## Wave 4 · 统计口径重做（✅ 2026-11-15 完成）

### 4.1 主统计量改为组合层

- 文件：`doc/chan/cases/run_cluster_stats.py`、`QAStrategy/chan/metrics.py`
- 改法：
  - 统计对象从"每腿收益"改为**组合日超额收益**（策略日收益 − 同期等权基准）；
  - 聚类 = 月份（后续可选标的分层双聚类）；
  - 输出：均值 CI、Sharpe CI、最大回撤分布；
  - 剔除尾部改为**剔除最赚的头寸**（先按头寸聚合，再剔除），不再按腿。

### 4.2 统一参数与股票池

- `run_obs_validation.py:270` 的 `ChanParams()` 改为 `trading_params()`；
- 所有报告显式写：`params_hash`、`universe`（30/232）、`adj_mode`、`benchmark`。

### 4.3 多重比较

- 新增 `doc/chan/cases/trials.jsonl`：登记每个被评估过的配置（参数、指标、日期）；
- 报告使用 Holm 或 BH-FDR 校正，并输出"最佳格子是否超过置换检验 95 分位"。

### 4.4 预登记确认脚本

- `doc/chan/cases/run_confirmation.py`：冻结参数，读取 `2026-11-14` 之后的台账，输出一次性结论；
- 验收：头寸级均值 CI 下界 >0 且组合超额 CI 下界 >0。

---

## Wave 5 · 评分模型与资金分配（✅ 2026-11-15 实现，默认关闭；校准未通过）

### 5.1 评分重做（`QAStrategy/chan/board.py`）

- 删除 `below_zero/touched` 加分（预登记已 blocked），改为可选开关；
- 用**经验贝叶斯收缩**：

```python
alpha = kappa * p_base
beta_ = kappa * (1 - p_base)
p_post = (wins + alpha) / (n_eff + alpha + beta_)   # kappa ≈ 20–50
se = sqrt(p_post * (1 - p_post) / (n_eff + kappa))
score = (p_post - p_base) / se                       # 信息比率
```

- 排序：`score` 降序；同分按 `n_eff` 降序（不是 security_id）；
- 分档：分位 10%/30% 保留，但增加"名额上限 = 可持仓数 ×2"，避免强市买入榜 97 只。

### 5.2 校准报告

- 新增 `run_score_calibration.py`：OOS Brier、可靠性曲线、十分位超额；
- 验收：Brier 优于 base_rate；十分位超额单调。

### 5.3 资金分配

- `portfolio.py:466`：按 `rank` 分数排序取前 `max_positions`，再加现金约束；
- 单测：打乱 `SYMBOLS` 顺序，结果变化 <5%。

---

## Wave 6 · 工程债（✅ 2026-11-15 全部完成，含 `params_hash` 默认切换与 D4 落库）

| 项 | 文件 | 做法 |
|---|---|---|
| 合并撮合内核 | `paper.py:205-529` / `portfolio.py:176-484` | 抽 `execute_day(state, day, cfg)`，两层只保留差异（回调/run_id/digest） |
| params_hash 拆分 | `params.py:44-75` | `effective`（参与计算）vs `declared`（标称）；哈希只含 effective |
| 模拟盘账户持久化 | `paper_job.py` | 新增 `account_<as_of>.json`（cash/holdings/peak），次日续跑 |
| 扫描编排迁移 | `QAWebServer/chan/rank.py` | 拆到 `QAStrategy/chan/scan.py`，WebServer 只做解析 |
| README 补齐 | `QAStrategy/chan/README.md`、`QAWebServer/chan/`、`QASU/chan/` | 列全模块与"未接线"状态 |

---

## 依赖与顺序

```text
Wave0 ─┬─> Wave1 ─> Wave2 ─> Wave4 ─> Wave5
       └─> Wave3 ────────────┘
Wave6 可与 Wave4/5 并行（不改变数值，除 params_hash）
```

- Wave1 若发现差异 >0，Wave2 必须先修对应结构问题，再进入 Wave3；
- Wave3 会改变信号集，**必须在 Wave2 之后**，否则新旧口径混在一起无法归因。

---

## 每批交付物模板

1. 改动清单（文件:行号）
2. 接口/字段变更（含前端契约）
3. 单测清单与运行结果
4. 对比报告（旧 vs 新），含 `params_hash`
5. 浏览器验收（涉及页面时）
6. 回退方法（开关/参数/回滚点）
7. 未解决项与风险

---

## 需要用户确认的授权点

| 事项 | 为什么需要确认 |
|---|---|
| Wave 3 切换 `b1_mode="strict"` | 改变信号集与全部基线 uid |
| `params_hash` 拆分（Wave 6） | 一次性破坏历史可比性，需要旧基线封存方案 |
| 采纳候选配置（若 Wave4 确认通过） | 策略默认值变更 |
| D4 数据库落库 | 新建集合与索引（此前仍未决） |


---

## Wave 4–6 执行记录（2026-11-15）

### Wave 4 · 统计口径

| 子项 | 状态 | 证据 |
|---|---|---|
| 4.1 组合层日超额 + 月份块 bootstrap | ✅ | `QAStrategy/chan/metrics.py`（`daily_returns`/`monthly_block_bootstrap`/`information_ratio`/`geometric_annualized`/`bootstrap_sharpe`/`bootstrap_max_drawdown`）；`doc/chan/cases/portfolio_stats_20261115_incremental*.md`（含 Sharpe 区间与回撤 p50/p95/最差） |
| 4.2 统一参数/股票池/基准 | ✅ | 报告 `scope` 写 `params_hash`、`universe`、`adj_mode=raw`、`benchmark`；基准固定为「当前样本 30 只等权」 |
| 4.3 多重比较 + 试验登记 | ✅ | `doc/chan/cases/trials.jsonl`、`register_trials.py`、`trials.py holm`；本批 7 条假设 Holm 后全部不显著 |
| 4.4 预登记确认 | ✅ | `doc/chan/cases/run_confirmation.py`（规格哈希 `b5d74fe130740370`），封存窗口 **FAIL** |

实测（232 只、流式口径、基准 = 30 只等权 CAGR +4.35%）：

| 配置 | 收益 | CAGR | 年化超额(算术) | 信息比率 | 超额 95% CI | p |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| no_capacity | −4.80% | −0.74% | −5.16% | −0.31 | [−19.39%, +9.13%] | 0.753 |
| capacity_5pct | −19.88% | −3.31% | −7.78% | −0.48 | [−21.61%, +5.82%] | 0.875 |
| reduce_50 | −3.03% | −0.46% | −4.78% | −0.29 | [−18.76%, +9.09%] | 0.735 |

封存窗口（2025-11-14 起，242 交易日、30 回合、胜率 13.3%）：日超额 −0.01%/日、
年化 −3.60%、95% 区间 [−22.77%, +15.06%]、p=0.658 → **G1/G2/G4 全部不过，FAIL**。

> 基准口径修正记录：把归档退市股一起等权会得到 −26.6%/年的退化基准，
> 因此基准固定为「当前样本 30 只」并在报告中标注，不冒充沪深 300。

### Wave 5 · 评分与资金分配

| 子项 | 状态 | 说明 |
|---|---|---|
| 5.1 经验贝叶斯 + 信息比率评分 | ✅ 默认关闭 | `board.score_candidate_eb`（kappa=30，`100*sigmoid(z)`）；`QA_SCORE_MODEL=eb` 启用；缺 `base_rate` 时退回 legacy 并在条目上标 `score_fallback` |
| 5.1 结构加分可关 | ✅ | EB 口径不使用 `below_zero/touched`；legacy 仍保留（默认不变） |
| 5.1 名额上限 = 可持仓 ×2 | ✅ | `assign_boards(max_buy=20)`，`rank.BOARD_MAX_BUY` |
| 5.2 校准报告 | ✅（结论负面） | `doc/chan/cases/run_score_calibration.py`：OOS Brier 技巧 1 日 −1.0%、5 日 +0.27%、20 日 −0.24%；十分位**不单调**（3/5/3 处违反）→ 不支持默认启用 EB |
| 5.3 资金按分数分配 | ✅ 默认关闭 | `PortfolioConfig.rank_weighting`；打乱插入顺序结果完全一致（单测） |

`rank_weighting=True` 实测更差：232 只 −30.18%（CAGR −5.30%，超额 −9.53%），
因此**保持默认关闭**，仅作为可复现实验开关。

### Wave 6 · 工程债

| 项 | 状态 | 证据 |
|---|---|---|
| 缓存 LRU + as_of 进键 | ✅ | `QAWebServer/chan/cache.py`（`BoundedCache`，128 条）、`rank.py`（键首项 as_of，60s 短缓存）；`hot.py` 只缓存 available/degraded |
| params_hash 拆分 | ✅ 默认已切 effective | `DECLARED_ONLY_FIELDS` 收录 10 个全仓无读取的标称字段；默认哈希 `8d7f0a89e9a71d22`（bi `b32e92a8459b1c75`、bi+strict `4f1ac0f906f6b801`），`declared_hash()` 保留旧值 `f623b480d2c0d584`（bi `99f582d1913702d6`） |
| 模拟盘账户持久化 | ✅ 快照 + 续跑 | `write_account_snapshot` 写 `account_<as_of>.json`（完整持仓/现金/未成交委托/止损状态）；`simulate(resume=snapshot)` 可续跑，`QA_PAPER_RESUME=1` 时 `close_job` 自动读取上一份快照（默认关，保持每日重算口径） |
| 合并撮合内核 | ✅ | 新增 `QAStrategy/chan/kernel.py`（`MatchState.execute_day`）；`run_portfolio` 与 `paper.simulate` 均委托同一状态机。真实行情 20 只 **444 笔逐笔一致、净值序列完全相等**（`kernel_equivalence_20261115.md`）；`test_paper` 的「simulate == run_portfolio」断言继续守住成交语义 |
| 扫描编排迁移到 `QAStrategy/chan/scan.py` | ✅ | 扫描/池化/打分/分档迁到 `SignalScanner.scan`，返回 `(payload, pooled)`；`QAWebServer/chan/rank.py` 只剩参数组装、缓存键（含 as_of）、TTL+LRU、single-flight 与 warming |
| 模拟盘账户续跑 | ✅ 开关默认关 | `MatchState.account_state()` 导出完整持仓（buy_date/entry_uid/中枢上下沿/reduced 标记）与未成交委托；`simulate(resume=...)` 恢复；`close_job(resume=True)` + `QA_PAPER_RESUME=1` 启用。验证：分段续跑与一次性运行 **444 笔逐笔一致** |
| README 补齐 | ✅ | `QAStrategy/chan/README.md` 增口径警示、模块表、统计口径与样本预算命令 |

### 剩余待确认项

| 事项 | 现状 |
|---|---|
| `b1_mode="strict"` 是否改默认 | 复跑更差（−19.52% vs −4.80%），不建议 |
| `params_hash` 默认切到 `effective` | ✅ 2026-11-15 已确认并切换（默认 `8d7f0a89e9a71d22`；`declared_hash()` 保留旧值供历史对照） |
| D4 `chan_paper_*` 落库 | ✅ 已建三集合与唯一索引（`paper_store_init_dev_20261115.json`），`QA_CHAN_PAPER_STORE=1` 启用；默认仍写本地 JSON |
