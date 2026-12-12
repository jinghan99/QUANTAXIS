# 龙头战法（`QAStrategy/dragon`）

定位：**只读研究/选股策略**。把《股市极客思考录》第 4–6 章的“行情 → 题材 → 龙头 → 买卖”翻译成可解释的因子与四区块洞察。

**边界**：不接交易网关、不初始化账户、不下单、不写行情集合；只写 `dragon_scan_*` 三个研究集合。

## 模块

| 模块 | 职责 |
| --- | --- |
| `QAIndicator/dragon/limits.py` | 涨跌停比例与价格（主板 10%、创业/科创 20%、北交所 30%、ST 5% 名称代理） |
| `QAIndicator/dragon/series.py` | SMA/ATR/分位/中位数/Wilson 等纯函数 |
| `QAIndicator/dragon/regime.py` | 行情开关 M1–M9（赚钱效应/中性/防守） |
| `QAIndicator/dragon/leaders.py` | 板块强度、龙头因子 D1–D13、候选评分 |
| `QAIndicator/dragon/tops.py` | 顶部风险 T1–T9（日线近似；T10/T11 分时未实现） |
| `QAIndicator/dragon/waves.py` | 第二春 S1–S10（A 浪/洗盘/突破/点火） |
| `QAFetch/dragon/inputs.py` | 只读输入：股票池、横截面、日线、板块成员（PIT 优先） |
| `QASU/dragon/repository.py` | `dragon_scan_*` 三集合与幂等索引 |
| `QAStrategy/dragon/scan.py` | 扫描编排与事件生成 |
| `QAStrategy/dragon/insight.py` | 四区块：提醒/事件/单股回测/后续概率 |
| `QAStrategy/dragon/backtest.py` | 单股多头回测（T+1、涨跌停、费用、滑点） |
| `QAWebServer/dragon/handlers.py` | `/dragon/api/*` 适配 |
| `QAWebServer/strategies/dragon.py` | 主后端挂载（dev） |

## 执行逻辑

1. `as_of` 默认取 `stock_day` 最近完整交易日；指定时不得晚于今天。
2. 股票池来自 `stock_list`，默认剔除北交所与名称前缀 ST；上限 `max_scan_universe`。
3. 板块成员优先 `funnel_board_memberships` 的 `as_of_date <= as_of` 最新 PIT 快照；缺失时退回 `stock_block` 当前快照，并标 `pit=false`、`basis=stock_block`。
4. 用最近 6 个交易日横截面计算行情开关；只保留概念板块（`board_kinds`），按板块涨停数、涨幅中位数、成交额排序选最题材。
5. 对选中板块的成员加载原始日线（涨跌停/成交额）与前复权日线（收益/形态），计算 D/T/S 因子。
6. 输出候选、事件、诊断；落库 `dragon_scan_runs/candidates/events`（环境隔离）。
7. 四区块按单证券按需计算，不依赖扫描结果。

### 状态

- run：`queued/running/completed/partial/failed/cancelled`
- 候选阶段：`candidate/leader/top_risk/second_wave_watch/second_wave_triggered`
- 候选角色（不改变 stage）：`龙一/龙二/涨停跟风/跟风`，按板块内评分顺序分配。
- 可交易标记：`tradable` + `gate_reason` + `position_scale`；防守行情（`regime_gate=True`）只保留龙一/龙二并折算 30% 仓位，其余角色不可交易；顶部风险与可选率先门槛始终不可交易。候选仍保留用于展示。
- 数据状态：`available/degraded/unavailable`，缺失字段显式列出。

## 已知近似与未实现

- 板块 PIT 依赖 `funnel_board_memberships` 覆盖；`stock_block` 是快照，不能用于历史回测。
- ST 仅按名称前缀代理，不是历史 PIT。
- 换手率/流通市值未采集；用成交额分位与量能放大代理。
- T10/T11 分时顶部信号、T12 停牌/监管、D14 龙虎榜、D15 基金持仓、S13 资讯刺激未实现。
- 第二春 A 浪为启发式识别（窗口最高/最低收盘），不是波浪计数。
- 第二春 `breakout`/`triggered` 需要 `gain_ok`（A 浪涨幅 >= 阈值）且 `retrace_in_zone`（v2 回撤 0.5–0.618）；弱 A 浪只保留 `none/washing`。
- 顶部硬信号只有 `T1&T2`、`T5`（`top_hard_signals` 可配置）；T9 跌破 MA10 自 v2 起是普通风险项。
- S7 突破还要求放量（成交额 > 1.5×20 日均额）；未放量只标记 `S7_price_breakout`，不进入 breakout。
- 同一证券可属于多个板块：候选按 `(environment, run_id, board_id, security_id)` 唯一保留，事件 ID 也包含 `board_id`，不会互相覆盖。
- 板块成员超过 `max_membership_age_days=7` 天会降级；`stock_xdxr` 除权日跳过涨跌停/收益；qfq 快照锚点晚于 `as_of` 时写入 `pit_warnings`。
- T8 在不足 20 根历史时列入 `unavailable`；M8/M9 缺数据时为 `null`。
- D11 次新使用 `stock_day` 首日（不是交易所上市日），数据缺口可能把老股误判为次新；D7/D12 是板块内相对量，不是绝对质量。
- M8/M9 每次扫描新增 `stock_day` 聚合与 `index_day` 查询；真实库耗时尚未测量。
- 概率为样本内历史频率，未做样本外验证，不构成收益承诺。

## 验证

纯计算与仓库测试（无需 MongoDB，使用包壳 bootstrap）：

```bash
cd /vol2/1000/fn/workspace/QUANTAXIS
python3 -m unittest \
  tests.QAStrategy.dragon.test_inputs \
  tests.QAStrategy.dragon.test_factors \
  tests.QAStrategy.dragon.test_parameters \
  tests.QAStrategy.dragon.test_backtest \
  tests.QAStrategy.dragon.test_scan \
  tests.QAStrategy.dragon.test_insight \
  tests.QAStrategy.dragon.test_pit \
  tests.QAStrategy.dragon.test_end_to_end \
  tests.QASU.dragon.test_repository \
  tests.QAWebServer.dragon.test_api \
  tests.QAWebServer.dragon.test_mount -v
```

结果：81 项通过（策略包，2026-12-12，含 v2 参数/板块口径/角色/交易门槛/书规则回测用例）；
`tests/QASU/dragon` 14 项、`tests/QAWebServer/dragon` 14 项通过。

真实数据扫描需要 MongoDB 配置与 `stock_day`/`stock_list`/板块成员覆盖；运行前按 AGENTS 0.1 报告副作用并获授权。前端见 `frontend/src/views/strategies/dragon/README.md`。
