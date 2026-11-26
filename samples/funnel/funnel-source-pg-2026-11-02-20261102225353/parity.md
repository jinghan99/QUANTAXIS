# 2026-11-02 源策略 vs QUANTAXIS 研究扫描对照

## 结论

**尚未达到逐项 parity。** 指标公式测试通过，但两边股票池、流动性下限、板块评分来源、XGB 概率来源和 QFQ 数据版本不同，导致候选集合不同。当前 QUANTAXIS 结果是可审计研究扫描，不是源策略的等价复现。

## 源策略扫描（PostgreSQL）

- scan_id: `561`
- status: `degraded_success`
- total: `4851`
- buys: `0`
- watches: `4`

| signal | security_id | name | sector | score | future_up | macro | sector | fund | tech |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| watch | SH:688766 | 普冉股份 | 半导体概念 | 49.0 | 64.15 | 40 | 93 | 60 | 68.2 |
| watch | SZ:002961 | 瑞达期货 | 参股券商 | 45.5 | 71.60 | 40 | 83 | 55 | 73.1 |
| watch | SZ:300400 | 劲拓股份 | 昨日高振幅 | 42.4 | 71.64 | 40 | 83 | 55 | 64.1 |
| watch | SZ:301571 | 国科天成 | 半导体概念 | 40.3 | 63.67 | 40 | 83 | 55 | 58.4 |

## QUANTAXIS 研究扫描

- run_id: `funnel-source-pg-2026-11-02-20261102225353`
- status: `partial`
- candidates: `493`
- buys: `0`
- watches: `38`
- universe: 源库成交额前 500 只 + 4 只源 watch 强制加入
- membership snapshot: `2026-10-30`（11-02 当日成员快照不存在）
- board score: 由 11-02 成员 K 线 `amount_change` 推导（`50 + amount_change * 35`，与源 10-30 `money_score` 公式拟合）

## 同名股票逐项对照

| security_id | 源信号 | QUANTAXIS | 差异原因 |
|---|---|---|---|
| SH:688766 | watch 49.0 | skip, scores empty | QFQ 窗口在 2026-08-28 出现 13.9x 相邻收盘比，触发 `qfq: adjacent close quality quarantine`；源扫描使用不同 QFQ 数据版本或未触发 |
| SZ:002961 | watch 45.5 | skip, `liquidity_hard_gate` | 成交额 2.05 亿 < 当前 493 只样本的流动性下限 10.49 亿；源扫描的 4,851 只全市场下限更低 |
| SZ:300400 | watch 42.4 | skip, `liquidity_hard_gate` | 成交额 2.58 亿 < 10.49 亿 |
| SZ:301571 | watch 40.3 | skip, `liquidity_hard_gate` | 成交额 2.80 亿 < 10.49 亿 |

## 根因分解

1. **股票池偏差**：当前为成交额前 500 + 4 只强制加入，源扫描为 4,851 只全市场；`liq_amount_quantile=0.3` 的金额下限随样本变化。
2. **板块评分来源**：11-02 无源 `board_daily_scores`，当前按成员 `amount_change` 推导；源 11-02 扫描的板块评分来自其运行时数据/缓存，不能证明同源。
3. **XGB 概率来源**：当前用冻结工件在 11-02 200 根 bar 上推理；源扫描使用 2026-10-14 的 XGB 概率快照，覆盖 4,847/4,851，属于 stale snapshot。
4. **基本面来源**：当前 PE 用 TTM EPS + 11-02 RAW close，PB 用报告 BPS；源扫描使用 TDX/估值快照口径。
5. **QFQ 数据版本**：688766 的 QFQ 相邻收盘异常在当前源快照中存在，源扫描信号未体现；需要核对源 QFQ 版本/除权事件，不能直接放宽 quarantine 掩盖。
6. **成员快照滞后**：11-02 使用 10-30 成员快照，已在 `membership_evidence` 记录 observed_date；未把 10-30 冒充 11-02。

## 下一步 parity 条件

- 使用**全市场 4,851 只**或注入全市场流动性下限，避免 top-500 样本偏差。
- 使用源扫描同版本的 QFQ/除权数据，先解释 688766 的 13.9x 异常。
- 使用源扫描同版本的板块评分、估值和 XGB 快照，或明确声明使用 runtime 模型。
- 对同一股票、同一 200 根 bar、同一参数逐项比较 `macro/sector/fundamental/technical/future_up/total/signal`。
- 在该条件满足前，不能宣称“与源策略完全一致”。
