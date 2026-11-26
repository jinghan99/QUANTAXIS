# `/chan/*` 真实 HTTP 烟测（2026-11-10 第二批）

覆盖本批新增能力：**多级别**（60m/D/W/M）、**信号榜**、**自选关注**。

## 环境

- 后端：`127.0.0.1:18089`（本批重启加载新路由；`run/start_backend.py --env dev`）
- 数据：`MONGODB_URI` → `192.168.1.35:27017`（共享 dev/prod）
- 授权：用户确认「按此方案执行」（含新建 `chan_watchlist` 集合与 `/chan/hot`）

## 1. 多级别

| 请求 | 状态码 | 结果 |
|---|---|---|
| `freq=D` | **200** | 485 根、笔 38、中枢 6 |
| `freq=W` | **200** | 104 根、笔 8、中枢 2（由日线聚合） |
| `freq=M` | **200** | 24 根（由日线聚合） |
| `freq=60m`（2026-09-01~） | **200** | **176 根**、笔 9，首根 `2026-09-01 10:30:00` |
| `freq=15m` | **200** | 704 根、笔 41（`stock_min.type=15min` 已存在） |
| `freq=15m`（早于数据起点） | **503** | `…无数据；该周期是否已采集取决于 stock_min.type=15min` |
| `freq=1m` | **503** | 显式 unavailable（未采集） |

修复：`chanhandler._load` 原先恒读日线，`freq` 只校验不生效；现按频率分派。
另修复 `stock_min` 查询 hint：原 `market_1_code_1_type_1_datetime_1` 实测 4.4~7.4s，
改用 `market_code_type_datetime` 后 0.04s。

## 2. 信号榜 `/chan/hot`

```bash
GET /chan/hot?limit=40&window=10&basis=bi   # 200, 首次 1~2s（缓存后 0.001s）
```

返回条目（2026-11-09）：

| 排名 | 标的 | 名称 | 类型 | 强度 | 确认日 |
|---|---|---|---|---|---|
| 1 | SH601869 | XD长飞光 | 一买 | 0.60 | 2026-11-09 |
| 2 | SH600487 | 亨通光电 | 一买 | 0.60 | 2026-11-05 |
| 3 | SH601899 | 紫金矿业 | 一买 | 0.60 | 2026-11-03 |
| 4 | SH688041 | 海光信息 | 二买 | 0.50 | 2026-11-04 |
| 5 | SZ300274 | 阳光电源 | 二买 | 0.50 | 2026-11-03 |
| 6 | SH601138 | 工业富联 | 一买 | 0.40 | 2026-11-09 |

- `meta.scope = {kind: turnover, days: 20, requested: 40, resolved: 40}`，服务端解析股票池；
- `meta.bias` 明写「取当前 stock_list，含幸存者偏差，非 PIT」；
- 冷启动若超过 25s 返回 **202 `warming`**，不返回空表；
- 测速：`limit=60` 0.72s、`limit=90` 0.97s、`limit=150` 1.77s（缓存后 0.001s）；
  后端刚重启时首次可达 12~25s（Mongo 连接池/索引冷），属已知现象，前端遇 `warming` 自动重试。

## 3. 自选 `/chan/watchlist`

| 请求 | 状态码 | 说明 |
|---|---|---|
| `GET`（空） | 200 | `{"count":0,"items":[]}` |
| `POST {"security_id":"SH600000","name":"浦发银行","note":"核心持仓"}` | 200 | 插入 |
| `POST {"security_id":"SH:600000"}` | 200 | 幂等更新，**保留** name/note |
| `POST {"security_id":"600000"}` | **400** | `security_id 需形如 SH600000` |
| `DELETE ?security_id=SH600000` | 200 | `{"removed":true}` |

集合与索引（真实库）：

```text
collection: quantaxis.chan_watchlist
indexes:    _id_ , security_id_1 (unique)
```

修复：`$set` 与 `$setOnInsert` 同写 `name/note` 触发 MongoDB
`would create a conflict at 'name'`（`OperationFailure`）；已拆分并加单测防回归。

## 4. 浏览器验收（Playwright，`127.0.0.1:19091`）

| 步骤 | 结果 |
|---|---|
| 打开 `#/strategies/chan` | 4 个级别面板：60 分钟 / 日线 / 周线 / 月线 |
| 网络 | `/chan/chart` ×4（60m/D/W/M）、`/chan/table`、`/chan/hot`、`/chan/watchlist` 全部 **200** |
| 点热门第 2 项 | 标的切到 `SH600487`，4 级别重新请求并重绘（148/447/97/23 根） |
| 「更多」抽屉 | 页签 `热门 6 / 自选 1 / 持仓 1`；`/desk/accounts` 与两个账户明细 200 |
| 持仓页签 | `SH600000 浦发银行 10000 股`，点击后切回该标的并重绘 |
| 加/移自选 | 按钮 `移出自选 → 加自选 → 移出自选`，toast 依次为「已移出自选」「已加入自选」 |
| console error | **0** |

截图：`.playwright-mcp/chan_final2.png`、`chan_drawer.png`、`chan_switch.png`、
`chan_drawer_watch2.png`。

## 5. 已知限制

- `stock_min` 仅 2026-09 起；60 分钟图默认裁剪起点并在卡片上标注。
- 信号榜冷启动可达 25s（受远端 Mongo 往返与后端启动竞争影响），前端自动重试。
- 信号榜为日线原始价（`adj_mode=raw`），非推荐、非交易信号。
