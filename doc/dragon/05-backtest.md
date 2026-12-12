# 龙头战法策略级回测（方法、口径与限制）

## 目的

回答"按日推荐能不能赚钱"，而不是"某只股票的历史信号是否有效"。逐日重放
历史 `as_of` 得到当日候选，再按统一成交假设计算前瞻收益。

## 命令

```bash
# 0) 先预热行情缓存（只读，约 1 分钟；冷读单日 70s → 热读 0.24s）
.venv/bin/python run/warm_read_cache.py --days 60

# 1) 逐日重放 + 前瞻收益（只读，不写任何集合）
.venv/bin/python run/backtest_dragon.py \
  --horizons 1,3,5,10,20 \
  --timeout-ms 300000 \
  --checkpoint .local/evidence/dragon-backtest-checkpoint-v2.json \
  --json-out .local/evidence/dragon-backtest-27d-v2.json

# 2) 中断后重跑同一命令即可续跑（--no-resume 强制重算）
```

## 数据来源与窗口

| 项 | 说明 |
| --- | --- |
| 候选 | `DragonScanner.scan(ScanRequest(as_of=当日))`，`repository=None` 且不传 `run_id` → **不写库** |
| 可回测日期 | `stock_day` 交易日 ∩ `funnel_board_memberships.as_of_date`（PIT 板块成员） |
| 当前覆盖 | 2026-11-03 起共 27 个交易日；`stock_block` 缺失，无更早兜底 |
| 行情 | canonical QFQ（`stock_day_qfq` + `stock_day_qfq_canonical`），消除除权跳空 |
| 基准 | 上证指数（`index_day` 000001）同持有期收盘对收盘 |

## 成交与费用假设

- 固定持有基线（`top1/top3/top5/top10/all`）：信号日（`as_of`）收盘后选出，**次日开盘买入**，持有 H 个交易日后**开盘卖出**。
- `tradable_only`：同一固定持有口径，只统计 `tradable=true` 的候选（v2 行情门槛/顶部风险过滤后）。
- `book_rules`：逐日模拟书中规则——8% 止损、顶部硬信号（`T1&T2`/`T5`）次日开盘退出、原始开盘涨停不买、卖出日跌停顺延（最多 3 日）。收益用 QFQ 开盘价，可交易性用原始价。
- 仓位：`book_rules` 每笔按 `position_scale` 折算（防守行情龙一/龙二 30%，其余 100%），`filled` 为未折算逐笔统计，`weighted` 为折算后统计。
- 费用：佣金 0.025%（最低 5 元/笔）、印花税 0.05%（卖出）、过户费 0.001%、滑点 0.05%（双边）。
- 收益按 1 万元名义金额换算股数，最低佣金按"每笔委托"生效。
- 未建模：停牌、T+1 限制（持有期 ≥1 日已满足）、资金容量与冲击成本；`book_rules` 已按原始价判定涨跌停，固定持有基线仍未判定。

## 指标定义

| 字段 | 含义 |
| --- | --- |
| `by_horizon.<H>.topN` | 当日排名前 N 的候选在持有 H 日后的净收益分布（全部候选） |
| `by_horizon.<H>.tradable_only` | 同上，只统计可交易候选 |
| `by_horizon.<H>.book_rules` | 书规则逐日模拟：成交数、跳过原因、退出原因、平均持有天数 |
| `regime` | 回放窗口的行情状态分布（`states`/`first_days`/`last_days`） |
| `mean/median/win_rate/p10/p90` | 均值、中位数、胜率、10%/90% 分位 |
| `portfolio_top5_daily` | 每日对 top5 等权组合、按日复合的累计收益与最大回撤 |
| `benchmark_equal_weight` | 同期全市场等权基准 |
| `top5_excess_vs_benchmark` | top5 均值 − 基准均值（未做显著性检验） |
| `sample` | 该 horizon 实际覆盖的交易日数与起止日期（越长的 H 覆盖越短） |

## 已知偏差（必须与数字一起阅读）

1. **幸存者偏差**：股票池与 ST 过滤使用当前 `stock_list`，历史退市/改名不可复原。
2. **样本期短**：27 个交易日、单一市场阶段，不能外推为策略有效。
3. **板块成员覆盖短**：`funnel_board_memberships` 仅 2026-11-03 起。
4. **复权收益不等于可成交收益**：QFQ 用于消除分红送转干扰，实际成交价仍为原始价。
5. **样本重叠**：相邻交易日的信号共享持有期，收益不独立，不能用普通 t 检验下结论。
6. **数据末端截断**：持有期越长，越晚的信号越缺少前瞻行情，计入 `无卖出行情`；20 日口径实际只覆盖 8 个交易日。

最近一次 v2 真实回放（2026-11-03..12-11，28 个交易日，全部防守行情）的结果与读法见
[06-book-alignment.md](06-book-alignment.md) 第 4 节。

## 性能与并发

- v2 起 `amount_history`（M8）改为**按回放窗口一次性聚合**（`stock_day` 按日期分组求总额），
  再按 `as_of` 切片；旧实现 `date <= as_of` 会扫描 830 万行并 `MaxTimeMSExpired`，M8 永远为空。
  一次性聚合在本机实测约 12 分钟（窗口约 265 天），之后每日重放约 20–30 秒。

- 2026-12-11 实测：单日横截面冷读 70.11s、热读 0.24s；逐日随机读 121 docs/s，
  按日期区间排序流式读 1641 docs/s（13.5 倍）。
- 420 日采集（8 worker）运行时读吞吐显著下降，`maxTimeMS` 会超时；
  回测前应确认无采集任务，或先跑 `warm_read_cache.py`。
- 断点文件记录已完成的 `as_of`，重复运行只补缺失日期。
