# 龙头战法 v1 实现

## 1. 后端文件

| 文件 | 说明 |
| --- | --- |
| `QUANTAXIS/QAData/dragon/bars.py` | `Bar`、证券身份、数值清洗 |
| `QUANTAXIS/QAIndicator/dragon/limits.py` | 涨跌停比例/价格 |
| `QUANTAXIS/QAIndicator/dragon/series.py` | SMA/ATR/分位/Wilson |
| `QUANTAXIS/QAIndicator/dragon/regime.py` | 行情开关 |
| `QUANTAXIS/QAIndicator/dragon/leaders.py` | 板块强度与龙头评分 |
| `QUANTAXIS/QAIndicator/dragon/tops.py` | 顶部信号 |
| `QUANTAXIS/QAIndicator/dragon/waves.py` | 第二春 |
| `QUANTAXIS/QAFetch/dragon/inputs.py` | 只读输入 |
| `QUANTAXIS/QASU/dragon/repository.py` | 三集合持久化 |
| `QUANTAXIS/QAStrategy/dragon/scan.py` | 扫描编排 |
| `QUANTAXIS/QAStrategy/dragon/insight.py` | 四区块 |
| `QUANTAXIS/QAStrategy/dragon/backtest.py` | 单股回测 |
| `QUANTAXIS/QAStrategy/dragon/contracts.py` | 状态/请求校验 |
| `QUANTAXIS/QAStrategy/dragon/parameters.py` | 参数与哈希 |
| `QUANTAXIS/QAWebServer/dragon/handlers.py` | HTTP |
| `QUANTAXIS/QAWebServer/strategies/dragon.py` | 主后端挂载 |

## 2. 接入点

- `QUANTAXIS/QAWebServer/strategies/__init__.py`：`STRATEGIES` 增加 `dragon`。
- `run/start_portal.py`：`public_configuration()` 增加 `dragon`。
- `frontend/src/app/router.ts`、`navigation.ts`：路由/导航/启用开关。
- `frontend/vite.config.mjs`：门户配置与 `/dragon/api/` 代理。
- `deploy/navigation/environments/*.json`：`dragon_upstream`。
- `deploy/navigation/nginx.conf.template`：`/dragon/api/`。
- `deploy/35/portal.nginx.conf`：生产端显式 503。

## 3. API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/dragon/api/defaults` | 数据日、参数、覆盖、未采集字段 |
| POST | `/dragon/api/scans` | 提交扫描，返回 run_id |
| GET | `/dragon/api/scans/{id}` | run 状态 |
| GET | `/dragon/api/scans/{id}/candidates` | 候选 + 事件 + `filtered` 淘汰明细 |
| GET | `/dragon/api/runs` | 历史运行 |
| GET | `/dragon/api/insight?security_id=...&run_id=...` | 四区块；传 `run_id` 时使用龙头事件，否则退回通用涨停/第二春信号 |
| GET | `/dragon/api/securities/{id}` | 单证券行情摘要 |

状态码：400 参数/JSON/证券身份、404 不存在、422 不可用、503 数据库/超时、500 其他。

## 4. 集合

| 集合 | 关键字段 | 索引 |
| --- | --- | --- |
| `dragon_scan_runs` | `run_id, environment, status, as_of, params_hash, regime_*, counts, filtered_count, pit_warnings, qfq_snapshot, diagnostics` | `(environment, run_id)` unique；`(environment, created_at desc)` |
| `dragon_scan_candidates` | `run_id, environment, board_id, security_id, rank, score, stage, evidence, top_risk, second_wave` | `(environment, run_id, board_id, security_id)` unique；`(environment, run_id, security_id)`；`(environment, run_id, rank)` |
| `dragon_scan_events` | `run_id, environment, security_id, board_id, event_id, event_date, event_type, stage` | `(environment, run_id, event_id)` unique；`(environment, run_id, event_date)`；`(environment, run_id, security_id)` |

只读：`stock_day`、`stock_day_qfq`、`stock_day_qfq_canonical`、`stock_xdxr`、`index_day`、`stock_list`、`funnel_board_memberships`、`stock_block`、`trading_calendar_days`。

## 5. 流程

```
as_of → 股票池 → 板块(PIT, 7 天时效) → 20 日横截面 → 行情开关 M1–M9
     → 板块强度排序 → 选最题材 → 原始/前复权日线 + 首日 + 除权日
     → D1–D13 → T1–T9 → S1–S10 → 候选/事件/过滤明细
     → 写 dragon_scan_* → 页面只读
```

输入层新增：`first_dates()`、`load_xdxr_dates()`、`amount_history()`、`index_trend()`、`qfq_snapshot()`；均只读且缺数据显式返回空/None。

## 6. 前端

- `frontend/src/views/strategies/dragon/DragonView.vue`
- `frontend/src/components/strategies/dragon/DragonInsightPanels.vue`
- `frontend/src/api/strategies/dragon/index.ts`
- 四区块复用 `PanelCard`/`StatCard`/`LineChart`/`StatusTag`/`SecurityTag`。
