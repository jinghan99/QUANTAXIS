# 缠论采集保存/调度（QASU/chan）

只负责**自选清单持久化**与**模拟盘作业调度**；撮合与台账在
`QAStrategy/chan/paper.py`、`paper_job.py`，行情读取在 `QAFetch/chan`。

## 模块

| 模块 | 职责 | 状态 |
|---|---|---|
| `watchlist.py` | `chan_watchlist` 集合的自选增删查（单文档写入，点击触发） | 已接线 |
| `paper_schedule.py` | 16:40 收盘作业 / 次日 09:35 确认作业注册（`QA_CHAN_PAPER=1` 才注册），失败重试 3 次；`QA_ADMIN` 关闭时仅写本地 | 已接线（默认关闭） |
| `paper_store.py` | `chan_paper_orders/fills/accounts` 落库（唯一键 `(environment, run_id, as_of)`，原子 upsert） | 已接线（`QA_CHAN_PAPER_STORE=1`） |
| `account_ops.py` | 只读账户操作点：实盘/回测账户的持仓与 `position_open/close`（转 Asia/Shanghai 交易日） | 已接线（`/chan/account-ops`） |

## 调度口径

- 时区：`Asia/Shanghai`（`CronTrigger(... timezone="Asia/Shanghai")`）；
- 16:40 生成次日开盘委托，写 `<ledger>/<run_id>/orders_<as_of>.json` 与
  `account_<as_of>.json`（现金/持仓/未成交委托/止损状态）；
- 次日 09:35 核对成交，写 `fills_<as_of>.json`，差异逐项列出，`status=pass|fail`；
- 台账目录默认 `~/.local/share/quantaxis-local/chan_paper`，**本地 JSON，不写数据库**；
- `QA_PAPER_RESUME=1` 时收盘作业读取上一份账户快照续跑（默认关，保持每日从空账户重算）；
- 同一任务不得在 dev 与 prod 同时启用，避免重复执行。

## 账户操作点（只读）

- 账户：`backtest` → `quantaxis.history`；`realtime` → `QAREALTIME.account`（经 `QASU.desk.AccountRepository` 复用）；
- 操作：`quantaxis.account_operations` 的 `position_open` / `position_close`；
- 导入持仓无逐笔操作 → 只返回成本线（`status=partial`），不推断买入日期；
- 不写任何集合。

## 未接线 / 已知限制

- `chan_paper_*` 集合与索引已创建（`doc/chan/cases/paper_store_init_dev_20261115.json`），
  写入仍由 `QA_CHAN_PAPER_STORE=1` 显式开启，默认只写本地 JSON；
- 模拟盘只做本地台账，不下单、不接交易网关；
- 账户续跑依赖上一份 `account_<as_of>.json`；缺失时退化为空账户并保持
  `resumed=false`。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QASU/chan -t . -q
/home/jinghan/.venvs/quantaxis/bin/python -m unittest tests.QAStrategy.chan.test_account_snapshot -v
```

落库冒烟（**会写库**，只按本次 `run_id` 写入并清理）：

```bash
/home/jinghan/.venvs/quantaxis/bin/python doc/chan/cases/run_paper_store_init.py --env dev
```

手工烟测（只写本地台账，不写数据库）：

```bash
QA_CHAN_PAPER=1 /home/jinghan/.venvs/quantaxis/bin/python -c "
from QUANTAXIS.QASU.chan.paper_schedule import run_close
print(run_close())"
```
