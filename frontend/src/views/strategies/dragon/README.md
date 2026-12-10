# 龙头战法页（`views/strategies/dragon`）

| 项 | 值 |
|---|---|
| 路由 | `#/strategies/dragon`（`app/router.ts`） |
| 后端 | `QUANTAXIS/QAWebServer/dragon/handlers.py`（`/dragon/api/*`） |
| 入口 | `DragonView.vue` |
| API | `api/strategies/dragon/index.ts` |
| 数据来源 | `stock_day`（原始价/成交额）、`stock_day_qfq`（形态/收益）、`funnel_board_memberships`（PIT）或 `stock_block`（快照，标 `pit=false`） |
| 存储 | 仅 `dragon_scan_runs` / `dragon_scan_candidates` / `dragon_scan_events` |

## 页面结构

1. 顶部：数据日、行情状态、候选数、事件数、过滤数、板块口径、运行状态。
2. 扫描：`scope=all`，可选 `as_of`；提交后递归 `setTimeout` 轮询 run 状态，避免请求重叠。
3. 候选表：排名、证券（`SecurityTag`）、板块、分数、阶段、涨幅、连板、成交额、顶部风险、第二春。
4. 流动性过滤表：被 20 日均额门槛淘汰的证券与原因。
5. 扫描事件列表；`pit_warnings` 以 info 提示（快照/除权/幸存者偏差）。
6. 选中证券的四区块：
   - 今日事件提醒
   - 事件明细
   - 单股资金回测（T+1、涨停不买/跌停不卖、费用/滑点、可配置止损）
   - 后续涨跌概率（1/3/5/10/20 日，样本量、Wilson 95%、基准降级、`signal_stats`）
   - 传 `run_id` 时使用龙头事件作为信号；否则退回通用涨停/第二春信号，并显示 `signal_basis`
7. 数据边界：换手率、分时、龙虎榜、资讯等未采集字段明确列出。

## 状态与空态

- loading / empty / error / partial 显式显示；错误不渲染为正常空表。
- `pit=false` 时页面显示“快照”，并在 run diagnostics 中提示不可用于历史回测。
- 板块快照过期、除权数据缺失、qfq 锚点晚于 `as_of` 时显示 `pit_warnings`。
- 概率样本不足时展示全样本基准，并显示“基准降级”与原信号样本数，不伪造信号概率。
- 缺失值统一显示 `—`。

## 验证

```bash
cd frontend && npm run build
cd frontend && npm test
```

当前结果：build 通过，63 个测试文件 / 326 项通过（含 `dragon-view`、`dragon-insight`）。

浏览器：打开 `http://127.0.0.1:19091/#/strategies/dragon`，核对四区块、网络请求 `/dragon/api/*`、console error，并留存截图。

> 本页只读研究，不提供下单、账户或持仓操作。
