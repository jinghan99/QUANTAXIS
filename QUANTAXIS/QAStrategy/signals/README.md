# 信号消息编排（QAStrategy/signals）

跨策略消息中心：把各策略的「信号」统一成一条可投递、可读回、可开关的消息。
不读数据库、不下单；读取在 `QAFetch/signals`，写入在 `QASU/signals`，
HTTP 适配在 `QAWebServer/signals`，各策略的消息转换在 `QAStrategy/<id>/signals.py`。

## 组件

| 模块 | 职责 |
| --- | --- |
| `contracts.py` | `SignalMessage`、渠道/类型目录（中文标签）、严重度、设置默认值与校验、稳定 `message_id` |
| `service.py` | `SignalDeliveryService`：按设置收集 4 个来源 → 过滤 → 幂等投递 → 写回执 |
| `risk.py` | 持仓止损/止盈规则：优先计划价（`funnel_position_tasks`），否则百分比阈值 |
| `../chan/signals.py` | 缠论：最后完整交易日重算日线买卖点，按确认/待确认窗口产出消息 |
| `../vpa/signals.py` | VPA：读取 `vpa_daily_scans` 的偏多/偏空判定与数据日方向性事件 |
| `../funnel/signals.py` | 漏斗：最近一次 completed/partial 扫描的买入/观察候选 |

## 执行逻辑

1. **数据日**：`QAFetch.chan.loader.DailyBarLoader.latest_complete_trade_date()`
   （`stock_day` 最后完整交易日）。缺失直接抛 `SignalUnavailable`，不补造。
2. **范围**：
   - `position`：账户持仓（`quantaxis.history` 每账户最新交易日 + `QAREALTIME.account`）
     并合并漏斗模拟盘计划（`funnel_position_tasks` 的 `pending_entry/open`）；
   - `watchlist`：`chan_watchlist`（`SH603986` 归一化为 `SH:603986`）；
   - `other`：已保存的全市场扫描结果（VPA 方向性扫描、漏斗候选），
     **不在请求时重算全市场缠论**，回执里明确说明。
3. **来源**：
   - 缠论：`ChanEngine(ChanParams(zs_basis=basis))`；已确认信号看 `confirmed_on`
     落在最近 `lookback_bars` 根 bar 内，待确认信号看 `observed_on` 落在
     `pending_bars` 根 bar 内；看空确认（或持仓看空）为 `critical`，
     看空待确认为 `warning`，看多为 `info`；
   - VPA：日线扫描 `bias` 为 bullish/bearish 出判定消息，`latest_events` 中
     `observed_on == 扫描数据日` 的方向事件出 `vpa_event`；扫描数据日落后于
     最后交易日时来源标 `degraded`，消息仍按扫描数据日标注；
   - 止损止盈：有计划价用计划价，否则用设置阈值；`metrics.basis` 标 `plan`/`threshold`；
   - 漏斗：只出 `buy`/`watch`，`skip` 不出。
4. **过滤**：渠道开关 → 类型开关 → 最低严重度 → 范围；被过滤条数写入回执。
5. **幂等**：`message_id = 环境|渠道|证券|信号类型|信号日期`；重复投递只更新内容，
   保留首次 `delivered_at` 与 `read_at`。同一 `deliver` 内按主键去重。
6. **回执**：逐来源 `status`（available/partial/degraded/unavailable/skipped/disabled/failed）、
   数据日、检查数、消息数、说明；任一来部分失败时整次投递为 `partial`，
   全部不可用为 `failed`，不会伪装成功。

## 数据口径

- 缠论数据日为最后完整交易日，`as_of`（投递数据日）与 `signal_date`（信号自身日期）分开，
  不把 3 天前的信号标成「今日」。
- VPA/漏斗数据日可能落后（例如 VPA 最新 2026-11-09、最后交易日 2026-11-13），
  消息保留原数据日并在来源回执注明。
- 所有价格是已采集的日线收盘/计划价；不引用实时行情，不生成概率或收益承诺。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest \
  tests.QAStrategy.signals.test_contracts \
  tests.QAStrategy.signals.test_service \
  tests.QAStrategy.chan.test_signal_messages \
  tests.QASU.signals.test_repository \
  tests.QAWebServer.signals.test_api -v
```

- `test_contracts`：默认设置、深合并、未知字段/类型/范围/取值拒绝、消息主键与标签。
- `test_service`：持仓/自选范围、类型与严重度过滤、VPA 落后降级、计划价与阈值止损止盈、
  其他范围、单来源失败隔离、幂等投递、dry-run 不写库。
- `test_signal_messages`：投递窗口、排序、严重度、`SH600018` 批量键归一化、缺失证券。
- `test_repository`：唯一索引、upsert 保留已读、筛选、汇总、设置读写、投递回执。
- `test_api`：查询参数、400/503 映射、设置保存、立即投递、标记已读。

真实数据烟测（只读预览，不写库）：

```python
from QUANTAXIS.QAStrategy.signals.service import SignalDeliveryService
receipt = service.deliver(trigger="manual", dry_run=True)   # 需要 input/repository 已装配
```

## 已知限制

- `other` 范围不重算全市场缠论；全市场缠论信号榜仍在 `/chan/rank` 按需计算。
- VPA 60 分钟扫描当前大量 `unavailable`，消息中心只消费日线扫描。
- 漏斗候选是研究结果，`production_eligible` 普遍为 false，消息不构成推荐。
- 消息只落 MongoDB，没有短信/邮件/推送通道；前端通过轮询刷新。
