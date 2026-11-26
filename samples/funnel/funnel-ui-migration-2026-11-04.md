# 漏斗列表/详情页迁移与日志流证据（2026-11-04）

## 实现

- 列表页：`QUANTAXIS/QAWebServer/funnel/web/index.html`
  - 发起扫描、预检、指标、扫描记录、最新候选预览。
- 详情页：`QUANTAXIS/QAWebServer/funnel/web/run.html`
  - 运行上下文、买入/观察/跳过/数据不可用计数、候选筛选/排序/分页、候选详情抽屉、运行日志控制台。
- 共享样式：`web/app.css`，通过 `/strategies/funnel/assets/app.css` 提供。
- 持久化：`funnel_scan_logs`，按 `run_id + sequence` 唯一追加。
- 接口：`/runs/{id}/summary`、`/runs/{id}/candidates`（筛选/排序/分页）、`/runs/{id}/candidate`、`/runs/{id}/logs`、`/runs/{id}/logs/stream`（SSE）。

## 真实数据验收

- 全量 11-03 运行：`5b7e85ecc9bb4416b2defaf344abd3bd`
  - `total=5048`，`signals={skip:5008, watch:40}`，`unavailable=2`，`average_total_score=38.49`。
  - `signal=watch&limit=3&sort=score` 返回天华新能、盛达资源、鹏辉能源。
  - `q=天华` 返回 `SZ:300390`。
  - 单只候选 `SZ:300390` 返回完整 `scores/details/evidence`。
  - 旧运行无持久化日志：`available=false`；SSE 立即发送 `event: done`。
- 有界真实扫描：`c448ed32849c4a0dbceccd775347a8c4`
  - `limit=80`，实际评分 76 只，`status=completed`，`watch=12`，`skip=64`，`buy=0`。
  - `funnel_scan_logs` 共 11 条：排队、预检、四层加载、评分进度、完成。
  - SSE 逐条推送并以 `event: done` 结束；增量游标 `after` 可继续读取。
- 首次 80 只扫描 `b6b6df...` 因 `socketTimeoutMS=16000` 小于四层加载耗时失败；已将漏斗 UI Mongo socket 超时提高到 120000 并重试成功。失败运行保留真实错误，不伪造成功。

## 浏览器验收

使用 headless Chrome 打开：

- `/strategies/funnel/`：列表页、扫描记录、快照指标 5578、最新候选预览。
- `/strategies/funnel/runs/5b7e85ec...`：5,048 候选详情、40 观察、2 数据不可用、候选表筛选/排序。
- `?security_id=SZ:300390`：候选详情抽屉，评分、依据、复权价格规划、技术指标、风险/容量、因子证据。
- `/strategies/funnel/runs/b6b6df...`：失败运行错误原文与日志控制台。

## 服务端口

| 服务 | 地址 | 状态 |
|---|---|---|
| 主后端 API / 采集 / 调度 / 漏斗+VPA 适配器 | `127.0.0.1:18089` | 200；`readiness=ready` |
| 漏斗策略 API/UI 适配器 | `127.0.0.1:18089` | 200 |
| VPA 策略 API/UI 适配器 | `127.0.0.1:18089` | 200 |
| 统一前端代理 | `127.0.0.1:19091` | 漏斗/VPA API 均代理到 18089 并返回 200 |

## 测试

```text
Ran 320 tests in 10.484s
OK (skipped=2)
```

新增：

- `tests/QASU/funnel/test_repository_views.py`：信号计数、候选筛选/查询/排序、单只候选、汇总、日志序列与增量、`save_result` 计数。
- `tests/QAWebServer/funnel/test_pages.py`：列表/详情页、共享资产路径穿越、候选筛选/详情/汇总、日志游标、非法参数、未知运行。
- `tests/QAWebServer/funnel/test_api.py`：阻塞运行的排队/预检日志断言。

## 11-04 定时任务现场

核验器 `verify_2026-11-04_running.log` 显示：

- 板块：`bd_9a538915...`，335 定义 / 18,802 成员，已完成。
- 资金流：`bf_3dba5262...`，318 板块，已完成。
- 基准：`2026-11-04` 收盘 3686.17。
- 财务：`fin_3e510c26...`，44,182 条。
- 日线：16:10 未留下 11-04 任务，`stock_day` 样本仍为 11-03。
- 漏斗快照：16:45 任务 `946ea88f...` 已完成，`status=partial`，`as_of_date=2026-11-04`，5,578 只成功 / 3 失败。
- 11-04 日线补采任务 `1538a378...` 已完成 `partial`，5,577 成功 / 4 失败；`SH:600000`、`SZ:000001` 的 `stock_day` 均为 2026-11-04。
- 11-04 核验器 `--check-only` 输出 `ready=true, missing=[]`：daily_bar_task、board_data_run、board_flow_run、funnel_bar_snapshot、benchmark、financial_run、stock_day_samples 全部满足。
- 11-04 全市场扫描：`bc4bff2380614ce384f2f8037e7b96ba`
  - `status=partial`，`processed=total=4761`，`buy=15`、`watch=40`、`skip=4706`、`unavailable=3`，平均综合分 52.12。
  - `universe_version=mongo:2026-11-04:top_amount:6000`，`decision_time=2026-11-04T23:59:00+08:00`。
  - `funnel_scan_logs` 198 条，包含排队、预检、四层加载、每 25 只评分进度、终态。
  - 买入前五：西测测试、博汇股份、步科股份、芯碁微装、固高科技。
  - 数据不可用 3 只：ST东时、ST东尼、ST思科瑞，原因均为 `raw price outside evidenced price limits`。
- 观察：全市场四层加载在 11-04 日线采集并发时耗时约 57 分钟；完成后评分约 2 分钟。加载阶段目前只有开始/完成日志，后续可增加分批进度日志。

