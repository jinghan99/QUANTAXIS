# 龙头战法（Dragon）文档索引

- 状态：**已实现；后端 62 项 dragon 测试通过；真实数据扫描已验证（2026-12-10，55 候选、PIT 板块口径）；浏览器验收未执行（本会话无 Playwright）**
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

## 快速口径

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
