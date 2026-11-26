# 2026-11-02 全市场流动性下限对照

## 本次执行条件

- run_id: `funnel-source-pg-2026-11-02-20261102225952`
- 股票池：成交额前 500 + 4 只源策略 watch 强制加入（493 只）
- 流动性下限：**全市场 30% 分位 = 1.5 亿**（不再使用 493 只样本的 10.49 亿）
- 成员快照：2026-10-30
- 板块评分：11-02 成员 `amount_change` 推导
- 参数：`qa_funnel_source_parity_v1`

## 源策略 11-02

- scan_id `561`，4,851 只，`degraded_success`
- 0 buy，4 watch：

| security_id | name | sector | score | future_up | macro | sector | fund | tech |
|---|---|---|---:|---:|---:|---:|---:|---:|
| SH:688766 | 普冉股份 | 半导体概念 | 49.0 | 64.15 | 40 | 93 | 60 | 68.2 |
| SZ:002961 | 瑞达期货 | 参股券商 | 45.5 | 71.60 | 40 | 83 | 55 | 73.1 |
| SZ:300400 | 劲拓股份 | 昨日高振幅 | 42.4 | 71.64 | 40 | 83 | 55 | 64.1 |
| SZ:301571 | 国科天成 | 半导体概念 | 40.3 | 63.67 | 40 | 83 | 55 | 58.4 |

## 同名股票逐项结果

### SH:688766 普冉股份

- QUANTAXIS：`skip`，无分数，`qfq: adjacent close quality quarantine`
- 数据核查：
  - RAW 2026-08-27 close `429.89`，2026-08-28 close `30.89`，2026-08-31 close `415.00`
  - QFQ 2026-08-27 close `421.885`，2026-08-28 close `30.3148`，最大相邻比 `13.92x`
- 结论：源快照的 8/28 RAW/QFQ 行存在异常。当前 quarantine 是正确的 fail-closed；源扫描可能使用了不同数据版本或未触发该检查。不能为 parity 放宽 quarantine。

### SZ:002961 瑞达期货

- QUANTAXIS：`skip`，`liquidity_hard_gate: liquidity_vol=0.73<0.80`
- 全市场流动性下限已生效，金额不再是拒绝原因；当前拒绝来自 11-02 成交量/前 5 日均量比 0.73。
- 源扫描的 `vol_ratio` 来自其 `flow_data`，缺失时可能使用默认/不同口径；当前使用 RAW K 线真实计算。需要核对源 `volume_ratio` 字段和来源后才能判定 parity。

### SZ:300400 劲拓股份

- QUANTAXIS：`skip`，已评分：macro 40，sector 58.2，fundamental 61，technical 77.1，total 39.64，probability 61.13，potential 64.79
- 拒绝原因：`capacity:profile_limit:reversion`（画像为 reversion，超过每画像上限）
- 源：watch 42.4，画像 `mixed->ma_cross`
- 差异根因：源 `_get_stock_profile_lean` 优先读取缓存画像；当前实现明确不使用缓存，按 200 根 bar 实时计算。画像不同导致容量画像桶和信号不同。这是有意的“无缓存画像”差异，需在 P2 决定是否复现源缓存或保留实时画像。

### SZ:301571 国科天成

- QUANTAXIS：`skip`，已评分：macro 40，sector 57.9，fundamental 73，technical 68.9，total 40.01，probability 56.32，potential 65.75
- 拒绝原因：`capacity:profile_limit:reversion`
- 源：watch 40.3，画像 `mixed->ma_cross`
- 差异根因同上：实时画像 vs 源缓存画像。

## 结论

- 全市场流动性下限修复了金额偏差，300400/301571 已进入评分；这不是指标公式错误。
- 仍未 parity 的剩余原因：
  1. 源画像缓存 vs 当前实时画像；
  2. 源 `volume_ratio` 来源/默认口径；
  3. 688766 QFQ 数据版本异常；
  4. 板块评分/基本面/XGB 来源差异。
- 下一步：P2 明确“源缓存画像是否复现”的决策；核对 `volume_ratio` 源字段；修复或排除 8/28 异常数据；然后在同一画像、同一 volume_ratio、同一板块/XGB 输入下再做逐项比较。
