# 龙头战法（Dragon）文档索引

- 状态：**v2 对齐已实现；dragon 测试 14（持久化）+81（策略）+14（接口）通过；真实数据扫描已验证（2026-12-10，55 候选、PIT 板块口径）；v2 回测实验进行中；浏览器验收未执行（本会话无 Playwright）**
- 策略 id：`dragon`
- 定位：只读研究/选股，不接交易
- 页面：`#/strategies/dragon`
- 后端：主后端 18089 `/dragon/api/*`

## 文档

| 文档 | 内容 |
| --- | --- |
| [01-spec-v1.md](01-spec-v1.md) | 因子口径、参数、PIT 与状态 |
| [02-implementation.md](02-implementation.md) | 模块、接口、集合与执行流程 |
| [03-acceptance.md](03-acceptance.md) | 测试矩阵、验收命令、浏览器与回退 |
| [05-backtest.md](05-backtest.md) | 策略级回测：命令、成交假设、指标与已知偏差 |
| [06-book-alignment.md](06-book-alignment.md) | 与原书规则的对齐清单、v2 变更、回测口径与证据 |

## 快速口径

- 参数版本 `dragon_v2`：只做概念板块、防守行情不交易、顶部硬信号 `T1&T2`/`T5`、第二春回撤 0.5–0.618。
- 行情开关 M1–M9；龙头 D1–D13；顶部 T1–T9；第二春 S1–S10。
- 板块成员优先 `funnel_board_memberships`（PIT），缺失退回 `stock_block` 并标 `pit=false`。
- 涨跌停：主板 10%、创业/科创 20%、北交所 30%、ST 5%（名称代理）。
- 收益/形态用 `stock_day_qfq`；涨跌停/成交额用 `stock_day` 原始价。
- 只写 `dragon_scan_runs/candidates/events`，按 `environment` 隔离。
- 每日调度：工作日 `18:15`、`18:45–23:45` 每 30 分钟（Asia/Shanghai），当日已完成则跳过；
  `QA_ENABLE_DRAGON_SCAN_JOB=0` 可关闭。此前无任何自动任务，页面长期无数据。

## 查询与写入约束（2026-12-10 修复）

| 位置 | 约束 |
| --- | --- |
| `first_dates` | 逐证券按 `(market, code, date)` 索引 seek；`$or` 混入无索引的 `security_id` 会全表扫描超时 |
| `load_xdxr_dates` | 按 `security_id` 查询（`stock_xdxr` 仅 `(security_id, event_id)` 索引） |
| `load_bars(qfq)` | 必须先取 `stock_day_qfq_canonical` 的 `snapshot_id`，再带该前缀查询 `stock_day_qfq` |
| 写操作 | `update_one` 不支持 `max_time_ms`（仅查询可用）；误用会让运行停留在 `queued` |

## 来源

因子设计来自 `doc/booknotes/02-龙头战法-量化因子清单.md` 与《股市极客思考录》第 4–6 章。

## 每日历史推荐（2026-12-11）

| 项 | 说明 |
| --- | --- |
| 数据 | `dragon_scan_candidates`/`dragon_scan_events` 冗余 `as_of`；索引 `(environment, as_of, rank)`、`(environment, as_of, event_date)` |
| 接口 | `GET /dragon/api/history?limit=30&top=10`（`limit` 1..250、`top` 0..50），按 `as_of` 倒序，同日多条取最新运行 |
| 页面 | 「历史推荐」表按交易日列出候选数/事件数/板块口径/当日前三，点击行打开抽屉查看当日候选 |
| 累积 | 每日调度每个交易日写一次；当日已完成则跳过，不重复写 |
| 回填 | `DragonRepository.backfill_as_of()` 幂等补齐历史文档（2026-12-11 已回填 55 条候选） |

注意：历史只从调度启用日之后前向累积；更早的日期没有推荐记录，如需回补须按日重跑扫描（写库，需单独授权）。
