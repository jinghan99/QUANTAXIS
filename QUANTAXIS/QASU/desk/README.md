# Desk 数据服务（只读）

驾驶舱与行情页面的数据访问层。只读取采集链路写入的集合，不创建索引、不写入行情、不切换数据源。

## 组件

| 文件 | 职责 |
| --- | --- |
| `QUANTAXIS/QASU/desk/market_repository.py` | 证券列表、行情总览、K 线查询；参数校验与显式不可用状态 |
| `QUANTAXIS/QAWebServer/desk/handlers.py` | Tornado 路由与错误映射（不写数据访问） |
| `run/start_backend.py` | 启动时注册 `/desk/*`，并复用同一个 `QASETTING.client` |

## 接口

| 路由 | 说明 |
| --- | --- |
| `GET /desk/overview` | `stock_list` / `stock_day` / `stock_day_qfq` / 任务数，以及沪深京各一只参考证券的最近日期 |
| `GET /desk/securities?query=&limit=` | 从 `stock_list` 检索证券，`limit=1..200` |
| `GET /desk/security-profile?security=` | 证券简介卡片：名称/市场、清单来源、已采集行业、最新不复权日线、前复权覆盖；缺失项返回 `null` 并在 `notes` 说明 |
| `GET /desk/kline?security=&start=&end=&adjust=` | K 线；`security` 必须是 `SH:600000` 形式，`adjust` 为 `qfq`（默认）或 `raw` |
| `GET /desk/trend-ranking?board_kind=&board=&limit=&offset=&min_score=&strong_only=` | 趋势榜只读查询；`board_kind=long_60|launch_20`，读 `trend_daily_scores` 最新成功运行 |

## 数据契约

- **前复权**：从 `stock_day_qfq` 按 `snapshot_id` 读取。快照是采集任务的窗口产物，仓库按与请求窗口重叠最大、且任务回执中确有该证券 QFQ 的任务选择快照；响应包含 `snapshot_id`、`anchor`、`snapshot_coverage` 与 `coverage=full|partial`。
- **不复权**：读取 `stock_day`，`coverage=raw`。
- 没有 QFQ 快照时返回 `503 unavailable`，**不会静默改用不复权**。
- 单次最多返回 `limit` 根（默认 2000），超出时返回窗口内最新的部分并标记 `truncated=true`。
- 价格单位 CNY，成交量单位为 100 股手，成交额单位为元。
- 计数使用 `estimated_document_count`，响应中 `counts_estimated` 明确标注。
- **证券简介**：只读聚合 `stock_list`（名称、来源、抓取时间、名称解码状态）、`stock_day`（最近两根不复权日线，用于收盘/涨跌幅/停牌判定）、`stock_day_qfq_canonical`（环境 `dev`、`status=completed` 的前复权覆盖与锚点）、`funnel_board_memberships`（近 400 天内 `board_type=industry` 的最新已采集行业）。不存在的证券返回 `404`；名称/行业/行情/快照缺失时对应字段为 `null` 并写入 `notes`，不猜名称、不换源。

## 性能

- `stock_day` 与 `stock_day_qfq` 使用既有唯一索引查询，全部带 `max_time_ms`。
- 快照选择先扫描 `market_data_tasks`（小集合），再用 `(task_id, market, code)` 唯一索引读取逐证券回执，避免对 800 万行 `stock_day_qfq` 做全表扫描。

## 验证

```bash
python -m unittest tests.test_desk_api -v
```

测试使用假仓库验证路由、状态码与参数传递，不读写真实行情。

手工核验（后端 18089）：

```bash
curl "http://127.0.0.1:18089/desk/overview"
curl "http://127.0.0.1:18089/desk/securities?query=000001&limit=5"
curl "http://127.0.0.1:18089/desk/security-profile?security=SH:600000"
curl "http://127.0.0.1:18089/desk/kline?security=SZ:000001&start=2026-08-01&end=2026-11-04&adjust=qfq"
```

## 边界

- 不提供账户写入、回测执行或交易能力。
- 不修改 `stock_day` / `stock_day_qfq`；所有写入仍归 `daily_collection`。
- 前复权快照覆盖率取决于采集任务窗口；界面必须展示 `coverage` 提示。


## 手工账户与持仓（`/desk/accounts`）

| 路由 | 说明 |
| --- | --- |
| `GET /desk/accounts?model=backtest\|realtime` | 账户摘要（权益、可用、持仓数） |
| `POST /desk/accounts` | 建账：`{model, cookie, initial_cash, portfolio}` |
| `GET /desk/accounts/{cookie}?model=` | 详情：现金、持仓、最近操作 |
| `POST /desk/accounts/{cookie}/funds` | 入金/出金：`{model, amount, note}` |
| `GET /desk/accounts/{cookie}/positions?model=` | 持仓列表 |
| `POST /desk/accounts/{cookie}/positions` | 建仓/加仓：`{model, security_id, quantity, price, note}` |
| `POST /desk/accounts/{cookie}/imports` | 期初导入：`{model, cash, positions:[{security_id, quantity, average_price, last_price}], portfolio, note}` |
| `DELETE /desk/accounts/{cookie}/positions/{security_id}?model=` | 按最新价平仓；`security_id` 允许裸 `SH:600000` 或浏览器编码形式 `SH%3A600000` |

- 回测账户写入 `quantaxis.history`（每交易日一份），实时账户写入 `QAREALTIME.account`；与既有 `/qifis`、`/qifi` 读取契约一致。
- `balance = 现金 + 持仓市值`，`available = 现金`。建仓从现金扣减，平仓按 `last_price` 回补。
- 期初导入（`source=desk_import`）把真实现金、成本价与现价分开保存：现金不因建仓扣减，`balance = 现金 + Σ(数量 × 现价)`，`position_profit` 为相对成本价的浮动盈亏；只允许导入账户自身重复覆盖，其他来源账户返回 `409 conflict`。
- 每次资金/持仓变更写入 `account_operations`，保留金额、变更后权益、备注与时间；期初导入记为 `position_import` 并附逐只数量/成本/现价。
- 这是研究记账，不连接交易网关、不产生真实委托；不处理手续费、T+1、涨跌停或停牌约束。
