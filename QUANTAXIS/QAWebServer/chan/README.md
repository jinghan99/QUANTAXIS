# 缠论 HTTP 适配层（QAWebServer/chan）

只做**参数解析、缓存与状态映射**，不做结构计算、池化统计或策略决策。
计算与编排在 `QAIndicator/chan`、`QAStrategy/chan`（`signals/board/scan/insight`），
持久化在 `QASU/chan`。

## 模块

| 模块 | 职责 | 状态 |
|---|---|---|
| `payload.py` | 解析 `/chan/chart`、`/chan/table`、`/chan/insight`、`/chan/replay` 查询参数并校验 | 已接线 |
| `rank.py` | `/chan/rank` 适配：组装 `ChanParams`、缓存键（含 `as_of`）、TTL+LRU、single-flight、`warming`；扫描逻辑委托 `QAStrategy/chan/scan.py` | 已接线 |
| `cache.py` | `BoundedCache`（128 条 LRU + TTL；`ttl<=0` 不缓存） | 已接线 |
| `scan_cache.py` | 扫描结果**落盘**（按 `as_of` 一份，重启/过期后直接读；新交易日自动失效） | 已接线 |
| `hot.py` | `/chan/hot` 热度榜扫描（近 90 天持仓/查看），失败不写缓存 | 已接线 |
| `replay_cache.py` | `/chan/replay` 回放结果缓存与 `warming` | 已接线 |
| `/chan/account-ops` | 账户买/卖操作点与持仓成本（只读，实盘/回测账户） | 已接线（`payload.parse_account_ops_query` + `build_account_overlay`） |

端点与 Handler 在 `QAWebServer/chanhandler.py`，路由登记在
`QAWebServer/server.py`（`/chan/chart|table|hot|insight|replay|rank|watchlist`）。

## 契约要点

- 缓存键含 `as_of`：新交易日不会命中昨日结果；`ttl<=0` 视为禁用缓存；
- 两级缓存：内存 TTL 15 分钟 + **落盘（`~/.local/share/quantaxis-local/chan_scan`）**；
  内存过期或进程重启后仍命中当日结果（`meta.cache=disk`），只有新 `as_of` 才重扫；
- **改动评分/扫描实现时必须同步 bump `RankScanner(score_version=...)`**，否则旧缓存会被继续使用；
- 缓存命中走 `RankScanner.peek()` 快路径，不占用扫描 worker（`RANK_EXECUTOR` 只有 2 个线程）；
- 只有 `available/degraded` 写缓存，`failed/unavailable` 不缓存，避免把错误固定成
  “正常空表”；
- 计算未完成返回 `warming`（HTTP 200）且前端显示“计算中”，不返回空列表冒充无信号；
- 响应字段与错误语义由 `payload.py` 与各 Scanner 决定，Handler 不二次加工数据。

## 账户操作叠加（`/chan/account-ops`）

`GET /chan/account-ops?symbol=SH601899&source=real|backtest&account=&start=&end=`

- `source=real` → `QAREALTIME.account`（`real_main`）；`source=backtest` → `quantaxis.history` 的账户日快照；
- 操作点来自 `quantaxis.account_operations`（`position_open` / `position_close`，含价格与数量）；
- 导入持仓没有逐笔操作时返回 `status=partial` 且 `holding.average_price` 供画成本线，
  `meta.notes` 明说“买入日期与价位不可推断”，不伪造买入点；
- 状态：`available`（有操作点）/ `partial`（仅成本线）/ `empty`（无持仓无操作）/ 4xx·5xx 显式错误。

## 未接线 / 已知限制

- `/chan/rank` 全市场（1000 只）冷启动约数分钟，期间页面处于 `warming`；这是缓存
  冷启动问题，不是数据缺失；
- 股票池为“当前在市代码”，含幸存者偏差；
- 前端 dev 代理前缀在 `frontend/vite.config.mjs`，新增前缀必须同步登记。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QAWebServer/chan -t . -q
```

浏览器验收：打开 `/#/strategies/chan`，把榜单范围切到「前 300 只」后应显示
`覆盖 290/300 · 缓存`、买入/观察榜计数与行数一致、代码+名称成对显示、console 无报错。
