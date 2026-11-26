# 漏斗策略需求诊断与实施阶段

> 文档状态：只读诊断完成，尚未实施代码变更  
> 适用范围：`QUANTAXIS/QAStrategy/funnel` 及其跨模块子包  
> 源项目基线：`thousand-stock-strategies`，commit `a17904498738c8aa7d27d1ffed7a1f5ce432e642`（2026-10-31）  
> 当前项目基线：`QUANTAXIS` 2.1.0.alpha2，`dev` 分支  
> 最后更新：2026-11-02

## 0. 文档定位

本文件是漏斗策略后续实现、评审和验收的**需求基线**。后续编码必须以此为依据；任何偏离（参数、公式、输入契约、状态语义、接口字段）都必须先更新本文件并说明原因，不能静默修改。

本文件只回答三件事：

1. 源项目的四层漏斗到底怎么算；
2. 当前迁移实现与源逻辑是否等价；
3. 后续按什么阶段补齐，才能产出可信的真实扫描结果。

本文件不构成启动服务、写数据库、采集行情、回测或交易准入授权。

---

## 1. 结论摘要

### 1.1 一句话结论

当前实现**不是“完全参考四层漏斗逻辑”**。它已经较忠实地移植了四层评分和大部分纯函数，当前主要缺口如下（参数层已在 P0-A 对齐）：

- **参数层（已对齐）**：2026-11-02 已将 `parameters_v1.json` 切换为源 `funnel_params.json` 值；对齐前的 20 项差异保留在第 3 节和 `parameter_diff_v1.json` 的历史记录中。
- **输入层部分迁移**：已新增只读源 PostgreSQL 快照适配；2026-10-30 产出 490 个候选 / 18 个 watch，2026-11-02 产出 493 个候选 / 40 个 watch。隔离 MongoDB 输入快照的 `MongoSnapshotInputs.load` 已完成并验证；共享行情集合加载、11-02 当日成员/评分快照、全市场覆盖和源策略 parity 仍未完成。
- **后处理层不完整**：股票池分类、涨停/停牌处理、策略路由、特殊股票 overlay、容量与相关性细节、pending pool 和报告没有完整迁移。

因此当前应被定义为：

> **“四层纯评分核心 + 严格 fail-closed 输入契约”的研究型重实现，不是完整的源策略迁移。**

### 1.2 可以确认的部分

- 宏观 80/40、板块 30%/70%、基本面成长/ROE/负债/流动性/北向、技术面双轨评分、四层权重融合、FutureUpScore、流动性惩罚、潜力分、层门、信号判定、相关性降级、容量限制等**纯计算逻辑**大部分与源项目一致或等价。
- 当前实现比源项目更严格：缺数据、缺证据、单位错误、日期不完整时返回 `unavailable`/`unsupported`，不使用代理概率、默认板块分、默认画像或旧缓存。
- 当前有独立的契约测试、源公式静态对照测试和真实单证券模型推理验证。

### 1.3 不能确认的部分

- 不能确认同一股票、同一日期、同一参数下，当前输出与源项目输出完全一致。
- 已确认源配置并完成 P0-A 参数切换，但同输入同参数的行为等价仍需 P2 parity harness 证明。
- 已有有界源 PostgreSQL 研究扫描（2026-10-30：490 个候选 / 18 个 watch；2026-11-02：493 个候选 / 40 个 watch），且 Mongo 快照与源 PG 快照 0 差异；但 11-02 与源策略 4 个 watch 仍未 parity，共享行情集合加载、11-02 当日成员/评分快照和全市场覆盖仍未完成。

---

## 2. 源项目四层漏斗逻辑

### 2.1 总流程

源项目 `FunnelSelector.run()` → `FunnelScanOrchestrator` → `_run_scan()`，核心顺序为：

```text
股票池
  → 宏观周期判断（MacroScanner）
  → 大盘风控（MarketRiskChecker）
  → 板块动量与资金流（SectorScanner）
  → 板块门控（sector gate）
  → 单股四层评分
      宏观层 → 板块层 → 基本面层 → 技术面层
  → 概率融合（XGB / FutureUpScore）
  → 特殊股票 overlay
  → 流动性/板块/层门惩罚
  → BUY/WATCH/SKIP
  → 相关性降级
  → 容量与 pending pool 限制
  → 输出/保存/报告
```

对应源码：

- `backend/src/domain/selection/funnel.py:6407` `_run_scan`
- `backend/src/domain/selection/funnel.py:4440` `_classify_universe`
- `backend/src/domain/selection/funnel.py:5030` `_apply_capacity_budget`

### 2.2 第一层：宏观

源码 `MacroScanner`（`funnel.py:667`）：

- 通过板块涨跌或候选池横截面判断周期：`early_cycle` / `mid_cycle` / `late_cycle` / `recession`。
- 每个周期有目标板块集合和风格。
- 单股得分（`funnel.py:852`）：
  - 属于当前周期目标板块：**80 分**
  - 否则：**40 分**
- 数据不可用时源项目有 `unknown` 默认周期；当前实现不允许 `unknown`，属于有意的 fail-closed 差异。

### 2.3 第二层：板块

源码 `SectorScanner.score_stock`（`funnel.py:1396`）：

- 有板块资金流时：`score = stock_flow_score * 0.3 + board_flow_score * 0.7`
- 没有板块资金流时，源项目会降级使用板块涨跌幅排名加分/减分。
- 板块门控（sector gate）由 `get_top_sectors` 等生成：`top_k=12`、`min_strength=55`、`min_coverage=0.05`、`min_count=50`。

当前实现 `scoring.py:368` 只保留 30%/70% 主路径，没有板块涨跌幅降级路径。这是有意收紧，但意味着**板块资金流和板块成员证据必须真实存在**，否则无法扫描。

### 2.4 第三层：基本面

源码 `FundamentalScanner.score_fundamental`（`funnel.py:2261`）的评分结构：

- 基准 50 分。
- 成长：营收增速 >20% +10，>0 +3，<-10 -10；净利增速 >15% +8，>0 +3，<-20 -10。
- ROE：>12% +8，>6% +3，<0 -10。
- 负债率：>80% -10，>50% -5。
- 成交额：>=5 亿 +10，>=1 亿 +5，<0.3 亿 -15。
- 北向持股比例：>1% +10，>0.3% +5，>0 +2，<-0.3% -8，<0 -4。
- PE/PB 估值：源项目有完整公式，但当前 `valuation_factor.stage = shadow`，生产分数影响为 0；源项目仍会生成估值原因。
- 分析师预期、股权激励：源项目当前禁用，返回 0。
- 红线（`funnel.py:2108`）：ST、股价过低、PE 亏损、PE 过高。

当前实现 `scoring.py:373` 覆盖了成长、ROE、负债、流动性、北向，但没有 PE/PB、股息率、换手率、流通市值和分析师/激励逻辑。由于估值因子是 shadow，数值上暂时接近；但**原因、字段完整性和未来生产切换不具备等价性**。

### 2.5 第四层：技术面

源码 `TechnicalScanner.score_technical`（`funnel.py:2773`）是“画像感知双轨评分”：

- 先计算画像：`trending` / `strong` / `breakout` / `reversion` / `mixed`。
- 双轨基础分都为 50：
  - 趋势轨：RSI、MACD、MA5/MA20/MA60、布林带、量比、KDJ、ADX、OBV、CCI、ATR、MA200、支撑/压力、趋势持续天数。
  - 回归轨：同一批指标按回归逻辑加减分。
- 最终分：`trend_score * w_trend + reversion_score * w_reversion`。
- 源项目对每个指标有独立 `try/except`，单个指标异常时继续；当前实现没有逐指标兜底，任一指标异常会使该股票 `unavailable`。
- 源项目技术面最低 30 根 bar；当前契约要求 200 根（MA200），更严格。

当前实现 `scoring.py:18` 的画像公式和 `scoring.py:64` 的技术评分与源码高度一致；`QAIndicator/funnel/indicators.py` 也是按源指标库移植。主要差异是**异常处理更严格、最低 bar 数更高、没有 entry_signal 输出**。

### 2.6 融合、信号与容量

源码单股融合（`_run_scan` 内，约 `funnel.py:7031` 起）：

```text
weighted_total =
    macro * profile_weight_macro +
    sector * profile_weight_sector +
    fundamental * profile_weight_fundamental +
    technical * profile_weight_technical

total = weighted_total * 0.78 + probability_blend * 0.22
total = max(0, total - risk_penalty)
total = overlay 混合（如适用）
total = total - liquidity_penalty - sector_gate_penalty
total = total - layer_penalty
```

信号：

- `BUY`：硬买门通过且总分 ≥ 动态 buy 阈值。
- `WATCH`：潜力门通过，或硬关注门通过且总分 ≥ watch 阈值。
- `SKIP`：其余。
- 近涨停/涨停：降级为 watch-only。
- 相关性：top_n 内 BUY 之间相关性 ≥ 阈值时降级为 WATCH。
- 容量：总上限、BUY/WATCH 上限、行业上限、画像上限、拥挤标签上限。

当前实现 `funnel.py:170` 的融合公式、`RuleCore` 的惩罚和信号函数基本一致；但当前 `_capacity`（`funnel.py:306`）是简化版，缺少源项目的 `entry_bucket`、`native_watch`、`sector_rank`、诊断字段和部分排序细节。

---

## 3. 参数基线对比：当前最重要的不等价点

源项目实际运行时通过 `FunnelParameterProvider.resolve()` 读取 `backend/src/config/funnel_params.json`，再 `_apply_resolved_params()` 写入 `FunnelSelector`。  

> **P0-A 已执行**：2026-11-02 已将运行时 `parameters_v1.json` 切换为源 `funnel_params.json` 值；当前差异为 0。以下 3.1 表记录切换前的 20 项差异，保留作审计证据；当前状态见 `parameter_diff_v1.json`。  
> P0 前，`parameters_v1.json` 的 `source_absent_domains` 曾列出多个域在源参数注册表中缺失，并用“代码默认值”补齐。

文件位置：

- 源配置：`thousand-stock-strategies/backend/src/config/funnel_params.json`
- 当前快照：`QUANTAXIS/QAStrategy/funnel/parameters_v1.json`
- 缺项域：`parameters_v1.json:451` `source_absent_domains`（P0-A 后为空）
- 当前阈值：`parameters_v1.json:295` 起
- 当前容量：`parameters_v1.json:427` 起

### 3.1 关键差异表

| 参数 | 源 `funnel_params.json` | P0-A 前 `parameters_v1.json` | P0-A 前影响 |
|---|---|---|---|
| normal buy/watch | 58 / 52 | 52 / 45 | 当前更容易产生 BUY/WATCH |
| warning buy/watch | 60 / 55 | 58 / 52 | 当前更宽松 |
| danger buy/watch | 65 / 60 | 65 / 60 | 相同 |
| normal watch_tech_relax | 4 | 0 | 当前 WATCH 技术门更严格 |
| warning watch_tech_relax | 3 | 0 | 当前更严格 |
| danger watch_tech_relax | 1 | 0 | 当前更严格 |
| danger buy_layers | 4 | 3 | 当前更宽松 |
| pending_pool_total_limit | 100 | 50 | 当前最终候选更少 |
| pending_pool_buy_limit | 20 | 12 | 当前 BUY 更少 |
| pending_pool_watch_limit | 40 | 30 | 当前 WATCH 更少 |
| per_sector_limit | 5 | 3 | 当前行业更集中限制 |
| per_profile_limit | 10 | 4 | 当前画像更集中限制 |
| 基础 weights | 0.20/0.25/0.15/0.40 | 0.15/0.25/0.25/0.35 | 基础权重审计不一致；当前有效权重使用 `risk_weights`，normal 为 0.30/0.25/0.25/0.20，与源码类常量一致 |
| sector_gate | 12/55/0.05/50/6/1.5 | 相同 | 一致 |
| liquidity_gate | 1.5/0.3/0.8/-0.2/8/5/3 | 相同 | 一致 |
| layer_gate | mixed/2.5/7.5/68/60 | 相同 | 一致 |

### 3.2 诊断结论

- **P0-A 前**，参数快照混合了源参数注册表、源码默认值和当前研究快照，不是源项目实际运行参数的完整镜像。
- 该可追溯性缺口已在 P0-A 处理：`source_absent_domains` 已清空，`raw_source_config` 使用完整源配置，差异报告归零。
- 参数哈希已重算为 `1e165b7218c2586e167ccb88937300a35774babf62da641f2d3de36bda18d005`；参数版本改为 `qa_funnel_source_parity_v1`。
- 参数对齐后，仍需 P2 parity harness 证明“同输入同参数输出一致”；参数一致不等于行为一致。

---

## 4. 当前实现映射与逐项对比

### 4.1 纯计算层

| 能力 | 源文件/函数 | 当前文件/函数 | 判定 |
|---|---|---|---|
| 宏观 80/40 | `funnel.py:852` | `scoring.py:361` | 公式一致；当前需要外部 phase |
| 板块 30/70 | `funnel.py:1396` | `scoring.py:368` | 主路径一致；当前删除降级路径 |
| 基本面成长/ROE/负债/流动性/北向 | `funnel.py:2261` | `scoring.py:373` | 主体一致；PE/PB/股息/换手/市值未实现 |
| 技术画像 | `funnel.py:3159` | `scoring.py:18` | 公式一致；当前无 entry_signal |
| 技术双轨评分 | `funnel.py:2773` | `scoring.py:64` | 公式基本一致；当前无逐指标兜底，200 bar |
| 大盘风控 | `funnel.py:2531` | `scoring.py:418` | 公式一致；当前需要外部 FG/指数 |
| 权重/层门/流动性/潜力/信号 | `funnel.py:4673-5030` | `scoring.py:436-619` | 大部分为逐行移植 |
| FutureUpScore | `future_up_score.py` | `scoring.py:324-359` | 一致 |
| 概率校准 | `probability_calibration.py` | `model.py:20` | 默认 Platt 一致；当前无 strategy/regime bias |

### 4.2 编排与后处理层

| 能力 | 源项目 | 当前 | 判定 |
|---|---|---|---|
| 股票池构建 | `get_stock_universe` | 外部 `StockInput` 列表 | 未迁移 |
| 停牌/涨停分类 | `_classify_universe` | 无 | 未迁移 |
| 涨停执行门 | `_apply_limit_up_execution_gate` | `funnel.py:250-260` 内联 | 部分实现；20cm/BJ 不完整 |
| 策略路由 | `route_strategy` | 无 | 未迁移 |
| 特殊股票 overlay | `SpecialStockStrategyEngine` | 外部 `SpecialOverlay` | 输入契约有，适配器无 |
| 相关性降级 | `_apply_correlation_dedup` | `funnel.py:306` 内联 | 简化；数据不足时当前抛异常 |
| 容量限制 | `_apply_capacity_budget` | `funnel.py:306` | 核心限制保留；诊断/entry_bucket/native_watch 缺失 |
| pending pool/报告 | `_persist_pending_pool`/`generate_report` | 无 | 未迁移；当前只保存研究运行 |
| 生产准入 | `_is_candidate_production_eligible` | 固定 false | 未迁移 |

### 4.3 输入契约层

当前 `contracts.py` 定义了源评分所需的显式输入：`RunContext`、`MarketInput`、`SectorInput`、`FundamentalInput`、`ProbabilityInput`、`SpecialOverlay`、`StockInput`。这是正确的方向，但真实加载器 `QAFetch/funnel/inputs.py:95` 仍为 `NotImplementedError`。

`inputs.py:61-85` 的预检固定返回四个 `unsupported` 和 `status='unavailable'`，所以：

> 即使现在有完整的 11-02 行情，`FunnelTaskManager._execute`（`tasks.py:107-112`）也会在 `preflight` 终止，不会进入 `load()`。

---

## 5. 需求诊断

### 5.1 参数需求（P0，必须先解决）

1. 明确权威参数来源：
   - 推荐：以源 `backend/src/config/funnel_params.json` 为 parity 基线；
   - 或者：明确当前 `parameters_v1.json` 是新的研究参数版本，不再声称源等价。
2. 完整捕获源配置的所有域，包括 `funnel_thresholds`、`weights`、`capacity_budget`、`sector_gate`、`liquidity_gate`、`layer_gate`、`limit_up`、`risk_penalty`、`potential_score`、`qfq_quality`、`valuation_factor`。
3. 在 `parameters_v1.json` 中记录每个字段的来源、源文件哈希、解析规则和缺失域处理方式。
4. 新增参数 parity 测试：读取源配置与当前快照，逐字段比较；有意差异必须进入显式 allowlist，不能默认忽略。

### 5.2 数据需求（P1）

| 数据 | 必须字段 | 当前状态 |
|---|---|---|
| 证券主数据 | `market/code/name/security_id/listed_date/is_st/suspended/board/minimum_lot` | `stock_list` 只有 market/code/name/volunit；缺 listing/ST/suspended/board/limits |
| 交易日历 | 有序、截止 as_of、交易所核验 | `QADate_trade.py:8135` 有 2026 三个错误日期 |
| 市场层 | phase、fear_greed、index_close、index_ma20、allowed_sectors、coverage、sample_count | `stock_block`、`index_day` 为空；无适配器 |
| 板块层 | stock_flow_score、board_flow_score、净流入、量比、成员证据 | `stock_block` 为空；板块接口仍失败 |
| 基本面 | PE/PB 及质量、营收/利润增速、ROE、负债、北向季度、股息、换手、流通市值、报告期/公告时间 | `financial` 为空；现有探测字段不完整 |
| 技术面 | 200+ 根 QFQ、anchor=as_of、RAW/QFQ 一致 | QFQ 有数据；11-02 未入库；停牌股 anchor 不是 as_of |
| 模型 | 工件/哈希/特征顺序/校准/训练边界/参数绑定 | 单证券验证通过；参数哈希语义待明确 |
| 特殊 overlay | 600497 策略或“明确不适用”的证据 | 无适配器 |

### 5.3 契约需求（需另行确认）

1. **停牌表示**：当前 `StockInput.validate_bars` 要求 `days[-1] == as_of` 且 `anchor == as_of`，停牌股没有当日 bar 会被判 `unavailable`，无法表达 `suspended=skip`。需要决定：排除、`unavailable`、还是新增停牌状态语义。
2. **涨跌停**：当前 `near_limit_up_low=9.0`、`limit_up_threshold=9.8` 对 20cm 和北交所不完整；需要按代码前缀/市场规则计算，或由输入显式提供。
3. **基本面 evidence 粒度**：`FundamentalInput` 只有一个 `Evidence`，但 PE/PB 是日频、财务是季频、北向是季频。需要拆字段证据或明确统一快照时间。
4. **模型参数哈希**：`funnel.py:100` 要求 `probability.parameter_hash == parameters.hash`，而模型 manifest 的训练参数哈希是 `8c27...`，当前策略哈希是 `b02e...`。需要区分“模型训练配置哈希”和“策略参数绑定哈希”，不能由调用方任意填充。
5. **路由字段**：如果保留源 `route_strategy`，需要把 `preferred_strategy/route_score/route_profile` 纳入 `CandidateResult`；如果不保留，必须在文档中声明为有意删除，并说明对模型校准的影响。

### 5.4 输出与验证需求

- 每只股票保留逐层分数、逐层原因、门槛、门控结果、容量结果、相关性结果。
- 扫描结果必须能保存并读回；`partial`、`unavailable`、`failed`、`cancelled` 不能显示为正常空结果。
- 构造数据只能证明契约，不能证明真实行情覆盖或策略收益。
- 真实扫描必须报告：数据日期、证券数、覆盖缺口、QFQ anchor、模型版本、参数哈希、候选/淘汰原因。

---

## 6. 实施阶段

### P0：冻结参数与基线（已完成，A 已采纳）

目标：确定“以哪套参数为准”，并让参数差异可审计。  
状态：2026-11-02 完成；`parameters_v1.json` 已切换为源值，差异为 0。

任务：

1. 读取并保存源 `funnel_params.json` 全文、哈希、commit。
2. 逐字段对比源配置与当前 `parameters_v1.json`。
3. 决策：
   - A. 以源配置为 parity 基线，更新当前快照；
   - B. 保留当前研究参数，但改名为独立版本，明确不等价。
4. 在 `source_manifest.json` 增加参数差异记录。
5. 新增参数 parity 测试。

验收：

- 参数差异表完整；
- 每个差异有“采用/不采用/待定”结论；
- 测试能在参数漂移时失败；
- 不启动扫描、不写行情。

### P1：输入适配与只读加载（研究路径已跑通，正式 MongoDB 路径未完成）

目标：把 `StockInput`/`MarketInput`/`SectorInput`/`FundamentalInput` 从 fixture 变成真实数据。  
状态：2026-11-02 已用源 PostgreSQL 快照完成有界研究扫描，并完成隔离 MongoDB 输入快照的 `MongoSnapshotInputs.load`；共享行情集合加载、11-02 板块真值快照和全市场覆盖仍未完成。

任务顺序：

1. 证券主数据快照：listing/ST/suspended/board/limits/lot。
2. 交易日历修正与核验（至少覆盖 200 日窗口）。
3. 市场层：phase、FG、指数、allowed sectors、coverage。
4. 板块层：个股/板块资金流、成员快照。
5. 基本面：估值、财务、北向季度、股息、换手、流通市值、公告时间。
6. 技术面：QFQ 窗口按 `snapshot_id + market + code + date` 读取，anchor 校验。
7. 特殊 overlay：600497 或明确不适用证据。
8. 实现 `MongoFunnelInputs.load()`，保持有界读取和超时。

验收：

- 单证券、10 证券、100 证券的有界读取通过；
- 每条输入都有 evidence；
- 缺数据返回 `unavailable/unsupported`，不补默认值；
- 不写行情、不启动扫描。

### P2：核心逻辑对齐

目标：在同一输入、同一参数下，当前评分与源评分可对照。

任务：

1. 参数对齐（P0 结论落地）。
2. 补 `route_strategy` 或明确删除。
3. 补特殊 overlay 适配。
4. 补股票池分类、停牌、涨停/20cm/BJ 处理。
5. 对齐容量、相关性、entry_bucket、诊断字段。
6. 建立 parity harness：同一 fixture 输入分别跑源纯函数和当前实现，比较分数/信号/原因。

验收：

- 四层分数在容差内一致；
- 信号一致或差异有明确原因；
- 相关性/容量边界测试通过；
- 源公式对照无 skip（源目录存在时）。

### P3：真实数据扫描

目标：产出可审计的研究扫描结果，而不是“能启动”。

任务：

1. 采集 11-02 行情（需单独授权写库）。
2. 核验全市场/声明子集的日期、QFQ anchor、覆盖缺口。
3. 运行四层扫描。
4. 检查逐层淘汰原因、候选、容量、相关性。
5. 保存并读回研究运行和候选。

验收：

- 扫描状态与业务结果一致；
- 候选数、淘汰原因、读回字段一致；
- `production_eligible=false`；
- 明确列出未完成项。

### P4：回测、样本外与生产准入（后续）

不在本阶段承诺。需要单独报告：

- 回测执行约束（T+1、涨跌停、停牌、费用、滑点）；
- 样本外/walk-forward；
- 模型校准验证；
- 生产参数治理和交易准入。

---

## 7. 测试要求

1. **参数 parity**：源配置 vs 当前快照，逐字段比较。
2. **公式 parity**：宏观、板块、基本面、技术、FutureUpScore、信号、容量。
3. **契约测试**：停牌、20cm/BJ、缺证据、未来时间、单位错误、相关性不足。
4. **集成测试**：真实 HTTP、Mongo 保存/读回、取消、partial。
5. **真实数据验证**：覆盖、QFQ anchor、逐证券回执，不允许用 fixture 替代。
6. **回归边界**：不能因为导入 QUANTAXIS 触发索引/账户副作用而把测试说成只读。

---

## 8. 开放决策

在进入 P1 前必须确认：

1. 参数权威：**已确认 A**，以源 `funnel_params.json` 为 parity 基线，2026-11-02 已切换运行时快照。
2. 股票池：全市场 5,808 只，还是声明子集？
3. 停牌股票：排除、`unavailable`、还是新增 `suspended` 状态？
4. 特殊 overlay：只支持 600497，还是先统一“不适用”证据？
5. 策略路由：保留源 `route_strategy`，还是明确删除？
6. 模型参数哈希：训练配置哈希与策略绑定哈希如何拆分？
7. 生产范围：本阶段是否只做 research，不接交易/回测？

---

## 9. 变更控制

- 本文件是基线；修改参数、公式、输入契约、接口字段、状态语义时，必须同步更新本文件。
- 每次实现批次必须说明：已实现、已验证、未验证、阻塞项。
- 不能把“测试通过”“HTTP 200”“进程存活”“集合非空”当作策略结果或数据覆盖成功。
- 不能为了产出候选而放宽 fail-closed 门禁；缺失输入必须显式返回 `unavailable/unsupported`。
- 任何生产/交易准入都必须单独授权。

---

## 10. P0 执行记录（2026-11-02）

P0-A 已确认并执行：运行时 `parameters_v1.json` 已切换为源 `funnel_params.json` 值。

新增/更新文件：

- `parameters_source_v1.json`：源 `backend/src/config/funnel_params.json` 的完整快照，含源 commit、文件 SHA256、规范化配置 SHA256。
- `parameter_diff_v1.json`：切换前 20 项差异的机器可读报告；切换后差异为 0，保留 `previous_difference_count: 20` 作审计。
- `parameters_v1.json`：运行时快照切换为源值；`parameter_version` 改为 `qa_funnel_source_parity_v1`；`source_absent_domains` 清空；`raw_source_config` 使用完整源配置；参数哈希重算。
- `source_manifest.json`：`parameter_baseline.status = source_parity_adopted`，`runtime_switch = performed`，差异数 0。
- `tests/QAStrategy/funnel/test_parameter_baseline.py`：参数基线防漂移测试；快照或差异报告变化时必须显式更新，不能静默漂移。
- `README.md`：增加参数基线与诊断文档入口。

P0-A 结论：

- 源参数文件 SHA256：`7d6fc0efd8cc9e1353274672a704b0c61cf4c542110ad7f7c5ecda166feefb8b`
- 切换前差异 20 项，集中在 `funnel_thresholds`、`weights`、`capacity_budget`；切换后比较差异为 0。
- 当前 `funnel_thresholds`、`weights`、`capacity_budget`、`sector_gate`、`liquidity_gate`、`layer_gate`、`limit_up`、`risk_penalty`、`potential_score`、`qfq_quality`、`valuation_factor` 均与源快照匹配。
- 参数哈希：`1e165b7218c2586e167ccb88937300a35774babf62da641f2d3de36bda18d005`
- 行为变化：BUY/WATCH 阈值、`watch_tech_relax`、danger 层数、容量/行业/画像上限已改变；必须通过 P2 parity harness 验证同输入输出。

实际验证：

```bash
python3 -B -m unittest tests.QAStrategy.funnel.test_parameter_baseline -v
# Ran 7 tests in 0.034s; OK
```

```bash
~/.local/share/quantaxis-local/venv/bin/python -B -m unittest tests.QAStrategy.funnel.test_parameters -v
# Ran 4 tests in 0.023s; OK
```

```bash
~/.local/share/quantaxis-local/venv/bin/python -B -m unittest \
  tests.QAStrategy.funnel.test_contract \
  tests.QAStrategy.funnel.test_parameters \
  tests.QAStrategy.funnel.test_parameter_baseline \
  tests.QAStrategy.funnel.test_scoring \
  tests.QAStrategy.funnel.test_model \
  tests.QAFetch.funnel.test_model_source \
  tests.QAFetch.funnel.test_inputs \
  tests.QAData.funnel.test_normalize \
  tests.QAIndicator.funnel.test_features \
  tests.QASU.funnel.test_repository \
  tests.QAWebServer.funnel.test_api -v
# Ran 64 tests in 1.592s; OK
```

说明：以上只验证参数快照、差异报告、契约和纯计算/HTTP 契约；**未启动服务、未写数据库、未执行真实全市场扫描**。

决策：

- **A 已采纳**：以源 `funnel_params.json` 为 parity 基线，运行时快照已切换。
- **B 未采纳**：不再保留“研究参数不等价”的运行时声明；历史差异仅作审计。
- 下一阶段进入 P1 输入适配；P2 再验证同输入行为等价。

## 11. P1 执行记录（2026-11-02）

已完成**有界源快照研究扫描**，并完成隔离 MongoDB 输入快照的正式加载验证；用于在共享行情集合四层加载器完成前验证真实输入、模型推理、评分、容量与结果质量。

新增文件：

- `QUANTAXIS/QAFetch/funnel/source_pg.py`：源 PostgreSQL 只读读取器；不写库、不建索引、不启动服务。
- `QUANTAXIS/QAStrategy/funnel/source_pg_adapter.py`：源快照到 `RunContext`/`MarketInput`/`StockInput` 的契约转换与模型推理编排。
- `QUANTAXIS/QAStrategy/funnel/result_quality.py`：候选唯一性、信号枚举、分数有限性/0–100、证据时间边界检查。
- `run/start_funnel_scan.py`：研究 CLI；输出 `samples/funnel/<run_id>/result.json` 与 `summary.md`。
- `tests/QAFetch/funnel/test_source_pg.py`、`tests/QAFetch/funnel/test_source_pg_live.py`、`tests/QAStrategy/funnel/test_source_pg_adapter.py`、`tests/QAStrategy/funnel/test_result_quality.py`。

真实扫描证据：

- 日期：2026-10-30；参数版本 `qa_funnel_source_parity_v1`。
- 股票池：源库成交额前 500 只中，RAW/QFQ 完整且共享 200 日窗口的 490 只。
- 结果：`buy=0`、`watch=18`、`skip=472`、状态 `partial`。`buy=0` 是当日买入门未通过的结果，不是扫描失败；可交付股票为 18 个 watch。
- 证据：`samples/funnel/funnel-source-pg-2026-10-30-20261102221954/result.json` 与 `summary.md`。
- 结果质量检查：0 错误。

11-02 研究扫描：

- 股票池：成交额前 500 只 + 4 只源策略 watch 强制加入，最终 493 只。
- 成员快照：2026-10-30（11-02 当日成员快照不存在，已在 evidence 保留 observed_date）。
- 板块评分：由 11-02 成员 K 线 `amount_change` 推导，公式 `50 + amount_change * 35` 与源 10-30 `money_score` 拟合（RMSE 0.003）。
- 结果：`buy=0`、`watch=40`、`skip=453`、状态 `partial`，质量检查 0 错误；使用全市场 30% 分位流动性下限 `1.5 亿`，不再使用样本下限。
- 源策略 11-02 扫描（scan_id 561）：4,851 只，0 buy，4 watch（688766/002961/300400/301571）。
- parity：**未达到**。688766 因 2026-08-28 RAW/QFQ 异常（13.9x）被 quarantine；002961 因真实 K 线 volume_ratio 0.73<0.80 被硬门拒绝；300400/301571 已评分但画像为 reversion，被 `profile_limit` 容量规则淘汰，源扫描使用缓存画像 mixed。根因与逐项对照见
  `samples/funnel/funnel-source-pg-2026-11-02-20261102225952/parity.md`。
- 证据：`samples/funnel/funnel-source-pg-2026-11-02-20261102225952/result.json`、`summary.md`、`parity.md`。

MongoDB 正式输入快照：

- 新增 `QASU/funnel/input_snapshot.py`（隔离集合 `funnel_input_snapshots` / `funnel_input_stocks`）、`QAStrategy/funnel/snapshot.py`（契约序列化）、`QAFetch/funnel/inputs.py:MongoSnapshotInputs`（正式快照加载）、`run/write_funnel_input_snapshot.py` 与 `run/start_funnel_mongo_scan.py`。
- 快照 `funnel-input-2026-11-02-parity-v1`：493 只，`amount_floor_yi=1.5`，成员快照 2026-10-30。
- Mongo 快照扫描：493 个候选，0 buy / 40 watch / 453 skip，状态 `partial`，质量检查 0 错误。
- 与同一输入的源 PG 扫描逐项比较：493 个 `security_id` 全部一致，`signal`、`scores`、`reasons` **0 差异**。证据：`samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v1/result.json`。
- 该路径不读取/覆盖共享 `stock_day`、`stock_day_qfq`；是冻结研究快照，不是生产行情链路。
- HTTP 验证：独立 `run/start_funnel.py --snapshot-id ... --port 18095`，preflight `ready`；提交 run `5e9ce387551f483fa705071e6c29622f`，终态 `partial`，`processed=493/493`；候选端点返回快照扫描候选。验证后已停止 18095，未影响 18089/18091。
- 源窗口 parity v2：`funnel-input-2026-11-02-parity-v2`，100 根技术窗口、30 根最低 bar、neutral volume ratio、全市场流动性下限 1.5 亿。002961/300400/301571 已进入评分；但画像为 reversion，触发 `profile_limit`，源为 mixed。当前 parity 被**源缓存画像/技术快照**阻塞；688766 仍有 QFQ 8/28 异常。详见 `samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v2/parity.md`。
- parity v3：`funnel-input-2026-11-02-parity-v3`，使用源 scan 561 实际参数 `parameters_source_scan_561.json`、100 根技术窗口、`profile_mode=neutral`。002961/300400/301571 的 technical 分与源**完全一致**（73.1/64.1/58.4），证明指标公式和技术窗口已对齐。剩余差异为 sector 57-60 vs 源 83-93、fundamental 61-73 vs 源 55-60，导致 future_up/total/容量排序不同；688766 仍 quarantine。详见 `samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v3/parity.md`。
- 全市场 11-02 扫描：`samples/funnel/funnel-source-pg-2026-11-02-20261103075148/`，4,808 只进入评估、4,807 个候选、0 buy / 4 watch / 4,803 skip，质量检查 ok。与源策略 watch 数量同为 4，但集合不同；002961/300400/301571 的技术分 73.1/64.1/58.4 与 fundamental 55.0 均与源一致，均因 `capacity:profile_limit:mixed` 被淘汰；688766 仍 QFQ quarantine。sector 57-60 vs 源 83-93 是最大剩余差异。详见该目录 `parity.md`。
- parity v4：`samples/funnel/funnel-mongo-funnel-input-2026-11-02-parity-v4/`，增加 `fundamental_mode=source_missing` 复现源扫描缺失财务指标的状态。002961 已成为 watch；300400/301571 的 technical 64.1/58.4 和 fundamental 55.0 均与源一致，但仍被 `capacity:profile_limit:mixed` 淘汰；688766 仍 QFQ quarantine。当前源 4 个 watch 中 1 个信号一致，2 个技术/基本面一致但容量不同，1 个 QFQ 数据异常。

实际验证：

```bash
QA_SOURCE_PG_DSN='<source-pg-dsn>' QA_MONGO_SNAPSHOT_ID='funnel-input-2026-11-02-parity-v1' \
python -m unittest \
  tests.QAStrategy.funnel.test_source_pg_adapter \
  tests.QAStrategy.funnel.test_result_quality \
  tests.QAStrategy.funnel.test_snapshot_serialization \
  tests.QAFetch.funnel.test_source_pg \
  tests.QAFetch.funnel.test_source_pg_live \
  tests.QAFetch.funnel.test_mongo_snapshot_inputs \
  tests.QAFetch.funnel.test_mongo_snapshot_live
# 106 项漏斗相关测试通过（含真实源快照与真实 Mongo 快照烟测）
```

数据口径与限制：

- 板块资金是成员 K 线 `amount × return` 的研究聚合，不是交易所主力资金真值。
- 北向、股息率、换手率、流通市值当前填 `0.0`，不参与当前基本面评分公式；必须在报告中显式说明。
- PE 由已公告报告 TTM EPS 与 RAW 收盘价计算，PB 由报告 BPS 计算。
- 当前没有 11-02 的板块成员/评分快照；11-02 及之后需要先补齐当日板块/成员快照，不能把 10-30 数据当作 11-02。
- 该扫描是研究结果，不是生产准入、回测收益或交易信号。

仍未完成：

- MongoDB 共享行情集合的正式四层加载（当前已完成隔离输入快照的 `MongoSnapshotInputs.load`，尚未切到 `stock_day`/`stock_day_qfq` 共享行情路径）。
- 11-02 当日板块成员/评分、指数、估值和 RAW/QFQ 同步。
- 源策略 `route_strategy`、特殊 overlay、停牌/20cm/北交所执行细节的 P2 对齐。
- 全市场 `5,808` 只的 bounded 扫描与容量/相关性对照。

## 12. 当前批次边界

本文件为只读诊断产物，不包含：

- 代码修改；
- 数据采集或写入；
- 服务启动/重启；
- 策略扫描；
- 回测或交易；
- 参数快照变更；
- 提交、推送或部署。

后续实施从 P0 开始，按本文件逐阶段确认。
