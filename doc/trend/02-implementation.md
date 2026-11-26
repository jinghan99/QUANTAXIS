# 趋势榜实施清单

- 状态：已实施（2026-11-26）
- 依赖文档：[01-spec-v1.md](01-spec-v1.md)、[04-decisions.md](04-decisions.md)

## 1. 架构

```text
stock_day_qfq (dev-qfq-canonical)
stock_day_qfq_canonical
stock_list
trading_calendar_days
        |
        v
QAFetch/trend/reader.py          只读、分块批量、maxTimeMS
        |
        v
QAStrategy/trend/universe.py     两个 profile 各自过滤
        |
        v
QAIndicator/trend/factors.py     纯因子计算
        |
        v
QAStrategy/trend/scoring.py      排名、EMA、滞回、标签
        |
        v
QASU/trend/repository.py         幂等 upsert、run 回执、最新结果读取
        |
        v
GET /desk/trend-ranking          只读
        |
        v
frontend TrendRankingPanel
```

原则：

- 不在 Handler 内计算或读写行情。
- 不在 import 时建索引或启动任务。
- 批量任务不阻塞 Tornado IOLoop。
- 两个榜单共用一次取数，但过滤、排名、EMA、滞回完全独立。

## 2. 模块职责

| 模块 | 职责 | 禁止 |
| --- | --- | --- |
| `QUANTAXIS/QAFetch/trend/` | 读取 canonical QFQ、清单、日历、元数据 | 不评分、不写库 |
| `QUANTAXIS/QAIndicator/trend/` | 回归、ER、均线、缩尾、百分位、EMA | 不读库、不决定股票池 |
| `QUANTAXIS/QAStrategy/trend/` | 参数、过滤、评分、排序、滞回、编排 | 不直接写 Mongo |
| `QUANTAXIS/QASU/trend/` | 写入、索引、回执、读取最新结果 | 不计算因子 |
| `QUANTAXIS/QAWebServer/desk/` | 参数解析、调用服务、错误映射 | 不堆放数据访问 |
| `run/run_trend_ranking.py` | CLI 入口、生命周期、参数装配 | 不承载业务规则 |

## 3. 新增文件

### 3.1 后端

- [x] `QUANTAXIS/QAFetch/trend/__init__.py`
- [x] `QUANTAXIS/QAFetch/trend/reader.py`
- [x] `QUANTAXIS/QAFetch/trend/README.md`
- [x] `QUANTAXIS/QAIndicator/trend/__init__.py`
- [x] `QUANTAXIS/QAIndicator/trend/factors.py`
- [x] `QUANTAXIS/QAIndicator/trend/README.md`
- [x] `QUANTAXIS/QAStrategy/trend/__init__.py`
- [x] `QUANTAXIS/QAStrategy/trend/params.py`
- [x] `QUANTAXIS/QAStrategy/trend/universe.py`
- [x] `QUANTAXIS/QAStrategy/trend/scoring.py`
- [x] `QUANTAXIS/QAStrategy/trend/service.py`
- [x] `QUANTAXIS/QAStrategy/trend/README.md`
- [x] `QUANTAXIS/QASU/trend/__init__.py`
- [x] `QUANTAXIS/QASU/trend/repository.py`
- [x] `QUANTAXIS/QASU/trend/README.md`
- [x] `run/run_trend_ranking.py`

### 3.2 修改文件

- [x] `QUANTAXIS/QAWebServer/desk/handlers.py`：新增 `GET /desk/trend-ranking` 与独立执行器
- [x] `run/start_backend.py`：构造趋势服务并注册路由
- [x] `QUANTAXIS/QASU/desk/README.md`：接口表补充
- [x] `QUANTAXIS/QASU/daily_schedule.py`：可选任务注册（默认关闭）

### 3.3 前端

- [x] `frontend/src/api/market/index.ts`：类型与 `getTrendRanking()`
- [x] `frontend/src/components/market/TrendRankingPanel.vue`
- [x] `frontend/src/views/market/MarketOverviewView.vue`：新增“趋势榜”标签与二级切换
- [x] `frontend/src/views/market/README.md`：接口、口径、状态说明

### 3.4 测试

- [x] `tests/QAIndicator/trend/test_factors.py`
- [x] `tests/QAStrategy/trend/test_scoring.py`
- [x] `tests/QAStrategy/trend/test_universe.py`
- [x] `tests/QASU/trend/test_repository.py`
- [x] `tests/test_desk_api.py`：新增假服务与路由测试
- [x] `tests/frontend/trend-ranking.test.ts`

## 4. 数据结构

### 4.1 `trend_daily_scores`

```text
environment, as_of_date, board_kind, security_id, market, code, name, board,
snapshot_id, actions_version, params_version, params_hash, run_id, computed_at,

trend_score, raw_score, ema3_score, rank,
f1, f2, f3,
slope_annual, r2, er,
ma5, ma10, ma20, ma60,
close, amount20,
strong, in_strong_list, strong_entry, tags[],
suspended_days, gap_days, one_word_days,
filter_status, filter_reason
```

`board_kind`：`long_60` / `launch_20`。

索引：

```text
unique (environment, as_of_date, board_kind, security_id)
query  (environment, as_of_date, board_kind, rank)
```

### 4.2 `trend_daily_runs`

```text
run_id, environment, as_of_date, board_kind, status: completed|partial|failed,
started_at, finished_at, snapshot_id, params_version, params_hash,
stock_list_count, eligible_count, scored_count,
excluded_counts: {st, listing, suspension, gap, liquidity, one_word, bj, stale, insufficient},
ema_history_days, hysteresis_available, errors[]
```

索引：

```text
query (environment, board_kind, as_of_date desc)
```

### 4.3 写入范围

- 只新增上述两个集合及索引。
- 不修改 `stock_day`、`stock_day_qfq`、`stock_day_qfq_canonical`。
- 只写 `environment=dev`。
- 每日结果先全部保留，不自动删除。

### 4.4 幂等

- 唯一索引 + upsert；同一 `as_of_date + board_kind + security_id` 覆盖。
- 成功后再清理同日期、同榜单、不同 `run_id` 的旧文档。
- 失败写 `failed` 回执，不把部分结果标为 `completed`。

## 5. 接口

```text
GET /desk/trend-ranking
```

参数：

| 参数 | 说明 |
| --- | --- |
| `board_kind` | `long_60`（默认）或 `launch_20` |
| `board` | `all`（默认，剔除北交所）/ `sh` / `sz` / `cyb` / `kcb` / `bj` |
| `limit` | 1–200，默认 50 |
| `offset` | >=0 |
| `min_score` | 0–100，默认 0 |
| `strong_only` | 0/1 |

响应字段见 [01-spec-v1.md](01-spec-v1.md) 与接口实现；至少包含：

- `as_of`、`computed_at`、`run_id`、`status`、`stale`
- `board_kind`、`label`、`window`、`min_bars`
- `params`、`universe`、`history`
- `ranking.items[]`：`rank/security_id/name/trend_score/raw_score/strong/in_strong_list/factors/close/amount20/tags`
- `methodology`、`warning`、`units`

错误语义：

- 参数非法：`400 failed`
- 该榜单无成功结果：`503 unavailable`
- 最新运行失败或部分完成：返回上次成功结果并 `stale=true`，带 `run_warning`

## 6. 前端

### 6.1 入口

行情中心 `/market` 的标签栏：

```text
全部股票 / 上证A股 / 深证A股 / 京证A股 / 创业板 / 科创板 / 自热股票 / 趋势榜
```

“趋势榜”内二级切换：

```text
中期趋势（60 日） / 趋势启动（20 日）
```

### 6.2 组件

`frontend/src/components/market/TrendRankingPanel.vue`：

- 摘要：`as_of`、计算时间、入池数、剔除数、强趋势数、完整/部分/过期状态。
- 筛选：板块、仅强趋势、最低趋势分、每页 20/50/100。
- 表格：排名、证券（`SecurityTag`）、趋势分、强趋势、因子 1、年化斜率、R²、因子 2 ER、因子 3、收盘价、20 日成交额、标签。
- 启动榜隐藏 MA60，显示 MA5/10/20。
- 行点击进入 K 线；行内可展开因子解释和过滤状态。
- loading / empty / error / stale 必须显式；不能用空表掩盖错误。
- 底部公式、权重、过滤规则、ST 非 PIT 限制、非投资建议。
- 启动榜提示：20 日短周期，换手更快、回撤风险更高。

### 6.3 状态与文案

- 无结果：明确原因，不显示“暂无数据”了事。
- `stale`：显示“计算结果截至 X，尚未覆盖最新交易日 Y”。
- 部分完成：显示部分原因和覆盖数量。
- 证券代码与名称统一使用 `SecurityTag`，缺失名称显示“名称未采集”。

## 7. 执行流程

```text
1. 解析 --as-of（默认最新 canonical 覆盖日）
2. 读取 stock_list、交易日历、canonical 元数据
3. 分块读取最近 75 根 canonical QFQ bar（每批 200–300 只，4–8 线程）
4. 对每个 profile：
   a. 过滤股票池
   b. 计算三因子
   c. 缩尾 + 百分位排名
   d. 合成 raw_score
   e. 读取前两日 raw/EMA 与昨日 in_strong_list
   f. 计算 EMA3、滞回、标签
5. 写入 trend_daily_scores、trend_daily_runs
6. 写后读回核验数量、排名和抽样因子
```

`--dry-run` 只计算并打印统计，不写库。

## 8. 命令

```bash
# 只计算
/home/jinghan/.venvs/quantaxis/bin/python run/run_trend_ranking.py \
  --as-of 2026-11-25 --dry-run

# 授权后写入
/home/jinghan/.venvs/quantaxis/bin/python run/run_trend_ranking.py \
  --as-of 2026-11-25 --write

# 接口
curl "http://127.0.0.1:18089/desk/trend-ranking?board_kind=long_60&limit=20"
curl "http://127.0.0.1:18089/desk/trend-ranking?board_kind=launch_20&limit=20"
```

## 9. 调度

- **默认注册**：日线采集任务启用时（`--enable-collection`），趋势任务随 `job_setup` 注册。
- 时间：工作日 **18:00–23:59 每 30 分钟**轮询，`Asia/Shanghai`，`max_instances=1`。
- 就绪条件：日线任务终态、覆盖最新交易日、canonical 覆盖 ≥90%、当日该榜单未完成。
- 轮询到就绪后执行两个榜单；后续轮询自动跳过。
- 开关：`QA_ENABLE_TREND_RANKING_JOB=0` 关闭，默认开启。
- 只写 dev，不得与 prod 重复运行。

## 10. 实施顺序

1. 纯计算因子 + 单测。
2. 过滤器 + 评分 + 单测。
3. Mongo 仓库 + run 回执 + mongomock 测试。
4. CLI dry-run，核对真实数据。
5. 授权后 `--write`，读回核验。
6. 接口 + 路由测试。
7. 前端组件 + 构建 + 单测。
8. Playwright 浏览器验收。
9. 更新各模块 README 与本目录文档状态。
