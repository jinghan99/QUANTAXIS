# ChanVPA 策略文档索引

策略 ID：`chanvpa`　｜　口径版本：`chanvpa_score_v1`　｜　阶段：**Phase 0/1 已交付（B2 单股闭环 + 洞察四区块）**

> 当前有 B2 的**结构 + 量价 + 评分 + 洞察四区块 + 只读 CLI**，可以产出诊断信号与明确缺失原因。没有接口、没有页面、没有写库；没有任何样本外证据，任何“策略有效”的说法都不成立。

## 文档

| 文件 | 内容 |
| --- | --- |
| [00-roadmap.md](00-roadmap.md) | 完整实现路线、阶段划分、门禁 G0–G5、未决事项 |
| [01-spec-v1.md](01-spec-v1.md) | 口径冻结点：身份/价格基准/量单位/时间/参数/哈希/状态 |
| [02-b2-model.md](02-b2-model.md) | B2 评分实现口径、硬门槛、真实运行结果 |
| [03-rank.md](03-rank.md) | 沪市 B2 上涨概率榜：口径、扫描、缓存、接口与限制 |
| [04-score-system-v2.md](04-score-system-v2.md) | 三评分体系（Chan/Supply/Demand/Trend）设计评审、可实施性与缺口 |
| [05-validation.md](05-validation.md) | 三评分预注册验证（样本内 + 事后留出均未通过）与 VPA 事件研究 |

## 代码归属（按职责模块，不集中到策略目录）

| 职责 | 位置 | 当前内容 |
| --- | --- | --- |
| 获取 | [`QAFetch/chanvpa`](../../QUANTAXIS/QAFetch/chanvpa/README.md) | 复用 VPA 严格证据入口的只读输入 |
| 数据 | [`QAData/chanvpa`](../../QUANTAXIS/QAData/chanvpa/README.md) | 前复权帧 → 缠论 `RawBar`、as_of 切片、序列一致性 |
| 指标 | [`QAIndicator/chanvpa`](../../QUANTAXIS/QAIndicator/chanvpa/README.md) | 参数契约、笔级量价、趋势环境、B2 评分 |
| 策略 | [`QAStrategy/chanvpa`](../../QUANTAXIS/QAStrategy/chanvpa/README.md) | 运行上下文、VPA 事件适配、B2 单股编排 |

## 进度

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| Phase 0 | 参数契约、序列适配、运行上下文、只读验收 | ✅ 已交付（53 项单测通过 + 10 只真实只读检查；默认窗口 730 天） |
| Phase 1 | B2 单股闭环 | ✅ 已交付（段落量价 + 评分 + CLI + 洞察四区块；88 项单测） |
| Phase 2 | B2 研究验证（A/B/C/D 组、五分位、预注册） | ⬜ 未开始 |
| 榜单 | 沪市 B2 上涨概率榜（两阶段扫描 + 缓存 + warming） | ✅ 已交付（2026-11-23） |
| 三评分 | Chan 40% / VPA 35%（Supply+Demand）/ Trend 25% + 有序门控 | ✅ Phase A–E 已实现（2026-11-23）；验证未通过，仅展示 |
| 信号可靠性 | 流式确认簿 + 本地信号簿，防止已确认信号消失 | ✅ 已实现（2026-11-25） |
| Phase 3 | HTTP + 页面 + 四区块 + 图表叠加 + 导航 | ✅ 已交付（含真实数据浏览器验收） |
| Phase 4 | B3 | ⬜ 未开始 |
| Phase 5 | B1（默认只研究） | ⬜ 未开始 |
| Phase 6 | 统一排序、全市场扫描、信号投递 | ⬜ 未开始 |

## 验证命令

```bash
# 指标层：参数 + 笔级量价 + 趋势 + B2 评分（43 项）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover \
    -s tests/QAIndicator/chanvpa -t . -v

# 序列适配（19 项）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover \
    -s tests/QAData/chanvpa -t . -v

# 策略层：上下文 + 事件适配 + 笔定位 + 洞察（26 项）
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover \
    -s tests/QAStrategy/chanvpa -t . -v

# 单股只读分析（不写库）
/home/jinghan/.venvs/quantaxis/bin/python run/analyze_chanvpa.py \
    --security SZ:000858 --window-days 730

# 只读真实数据验收（不写库）
/home/jinghan/.venvs/quantaxis/bin/python doc/chanvpa/cases/preflight_series.py
```

## Phase 0 实际验收结果（2026-11-17，Ubuntu quantaxis 环境）

`preflight_series.py` 默认口径：终点 = 最新**采集完整**交易日，起点 = 终点 − 730 自然日
（由 `parameters_v1.json` 的 `analysis_window_days` 提供），10 只 canonical QFQ：

- 实际窗口 `2024-11-16 ~ 2026-11-16`，`analysis_window_days=730`，每只 484 根（2024-11-18 起）。
- 汇总：`completed=8`、`unavailable=2`、`failed=0`。
- 可用样本均为 `snapshot_kind=canonical`、`snapshot_id=dev-qfq-canonical`、`coverage=full`、`price_basis=qfq`、`volume_unit=shares`。
- 结构可算：例如 `SH:601899` 48 笔 / 2 中枢；`SZ:000858` / `SH:601318` 各 2 个已确认信号（B1、B2）；`SZ:300059` 1 个（B1）。
- 不可用原因逐条保留：`SH:688981` 为 `calendar_coverage_verified`（区间内日历覆盖不足）、`SZ:002594` 为 `volume_comparable`（送转/配股导致量不可比），**没有回退原始价或旧快照**。
- 注意：这里的信号仅证明“结构链路可跑通”，**不是策略结果**，也不能与缠论页面（`adjust=raw`）的数字对比。
- 窗口可在命令行覆盖：`--window-days 1095`、`--start ... --end ...`；Phase 3 起该数值必须在页面展示并允许调整。

## Phase 1 实际结果（B2，2026-11-17）

```bash
run/analyze_chanvpa.py --security SZ:000858   # 730 天 / 484 根
```

- `status=completed`，`snapshot_kind=canonical`，`structure_price_basis=qfq`，`volume_unit=shares`。
- 1 个已确认 B2（确认日 2026-09-18）：`score=65 C`，`回撤=93.17%`，`回调量比=0.648`，`RR=7.82`。
- 硬门槛不通过：**确认日未出现需求增强**。`executable=false`。
- 其他抽样：SH:600000 / SZ:000001 / SH:601899 / SH:600519 / SZ:300059 无 B2；
  SH:601318 有 B2 但需求与 RR（0.73）不通过。
- 结论：链路可用，且**没有把不合格结构说成买点**。这还不是策略有效性证据。

洞察四区块（`--insight`）实测：

```
SZ:000858  insight=partial
  alerts  2026-11-16：无今日事件提醒（is_today=true）
  events  total=1 confirmed=1 invalidated=0；2026-09-18 评分 65 C，不可执行
  backtest unavailable：没有通过门槛的可执行 B2 信号，不做资金回测
  probabilities insufficient_samples；cohort=1；1/3/5/10/20 全部按 min_samples=20 不展示百分比

SH:601318  alerts=1 warning：今日确认 B2 但未通过门槛（需求未出现；RR 0.73）
```


## Phase 3 已实现（页面与接口）

- 页面：`frontend/src/views/strategies/chanvpa/ChanVpaView.vue`，路由 `#/strategies/chanvpa`；
- 图表：共享 `KlineChart` + `chartMapping.ts`，K 线 + 笔/中枢/买卖点 + VPA 标记
  （标记 55 个，可开关）；后端 `QAStrategy/chanvpa/chart.py` 只做字段裁剪；
- 导航：左侧“研究工作台 → ChanVPA 策略”（`researchNav`），门户配置新增 `chanvpa` 键；
- 接口：`GET /chanvpa/api/defaults`、`POST /chanvpa/api/analyze`（只读、线程池、请求体 ≤4KB）；
- 四区块组件：`ChanVpaInsightPanels.vue`；缺失/样本不足原样显示原因；
- 窗口：页面展示并允许调整 `window_days`，随值给出调整建议。

验收状态（2026-11-19）：

| 项 | 结果 |
| --- | --- |
| 后端契约测试（含真实 Tornado HTTP） | 16 项通过 |
| 前端 Vitest | 263 项通过（含新增 3 项） |
| `vue-tsc + vite build` | 通过 |
| 临时 HTTP + 真实数据（SH:601318） | 200；B2 评分 66 C；回测 `unavailable`；概率 `insufficient_samples` |
| 浏览器打开新页面 | 导航/路由/四区块/错误态正常 |
| 真实数据浏览器验收 | **通过**（2026-11-19，重启 dev 后端后） |

浏览器实测（`#/strategies/chanvpa`，SH:601318，730 天）：

- 页面显示 `已完成`、`纯前复权`、`canonical`、参数 `d8aa44c9f831a246`；
- B2 行：确认日 2026-11-16、评分 66 / C、不可执行、回撤 44.64%、量比 0.62、RR 0.73；
  原因“确认日未出现需求增强；风险收益比 0.73 < 2.0”；
- 四区块：今日提醒“无今日事件提醒”；事件明细 1 条；资金回测回退“结构口径”并显示
  +1.38% / 回撤 0.52% / 0 回合（标注仅研究）；概率显示买入 52.81% / 卖出 47.19% /
  持平 0.00%，标注“基准率降级 / 基准样本 481”；
- 网络：`defaults`、`analyze` 均 200；**console error = 0**；
- 截图：`.playwright-mcp/chanvpa_page_real_full.png`、`.playwright-mcp/chanvpa_chart_overlay_v2.png`（本地证据，不提交）。

无 B2 空态修复（2026-11-22）：

- 实测 `SH:600030`：`盘整 / 1 中枢 / 30 笔 / 收盘位于中枢内`，窗口内 B1–S3 全为 0；
- 页面展示：结构摘要、最近 10 条量价事件（`需求/承接/供应`，状态中文化）、
  同期买入持有 `-16.47%`、基准回撤 `24.80%`、买入概率 `45.74%` / 卖出 `53.43%` / 持平 `0.83%`；
- 标签为“基准率（无信号样本）”，并明确“不是策略收益/不构成指令”；
- console error = 0。

页面记忆与概率口径（2026-11-22）：

- 上次证券/窗口写入 `chanvpa.lastSecurity` / `chanvpa.windowDays`，刷新后自动恢复 SH:601318 与 730 天；
- 四区块已移到图表上方；条件样本不足时展示基准率，不再显示 `—`；
- 回测优先可执行 B2，缺失时回退结构口径并标注“仅研究”。

图表叠加实测（2026-11-19）：

- 486 根 K 线 + 42 笔 + 2 中枢 + 176 分型 + 2 个买卖点 + 55 个 VPA 标记；
- 工具箱自动开启“缠论分型/笔/中枢/买卖点”；中枢框与笔线可见；
- 量价标记开关可关闭；console error = 0；`analyze` 200。

## 已知限制

- 未做 PIT（point-in-time）可得性验证：`decision_time` 取当前时间，属回顾性重建。
- VPA 的日历全覆盖要求会让停牌/缺口证券直接 `unavailable`；结构可算但量价缺失时输出
  `partial` 且不可执行（D1 已定）。
- 未创建任何 MongoDB 集合与索引；`preflight_series.py` 与 `run/analyze_chanvpa.py` 只读。
- 未做 B3/B1、组合回测、全市场扫描与信号投递。
- 榜单只含当前 `stock_list`（退市股缺失），概率为样本内频率/收缩，未做样本外验证。
- 已确认信号通过本地信号簿（`~/.local/share/quantaxis-local/chanvpa_signals`）跨日保留，
  避免滚动窗口重算导致信号消失；该簿为本机缓存，不跨机器共享。
- 洞察四区块与图表叠加已可用；真实样本的 B2 队列只有 1 只，概率仍为 `insufficient_samples`。
- 图表标记为固定规则筛选（核心量价事件、最多 80 个），不支持按类型筛选。
