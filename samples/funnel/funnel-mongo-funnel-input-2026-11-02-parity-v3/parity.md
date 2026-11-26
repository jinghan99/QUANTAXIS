# 2026-11-02 parity v3：源扫描参数 + 100 bar + neutral profile

## 执行条件

- snapshot_id: `funnel-input-2026-11-02-parity-v3`
- 参数快照: `parameters_source_scan_561.json`
  - 来自源 `backtest.funnel_scan_parameter_snapshots` scan_id 561
  - base buy/watch 52/45；warning 58/52；warning `watch_tech_relax=2`
  - weights 0.15/0.25/0.25/0.35；capacity 50/12/30；per sector/profile 3/4
- 技术窗口 100，最低 bar 30，`profile_mode=neutral`（mixed, w_trend=0.5）
- `volume_ratio_mode=neutral`；全市场流动性下限 1.5 亿
- 股票池 493（top 500 + 4 源 watch）

## 技术分已对齐

对三只可评分源 watch，technical 分数与源 **完全一致**：

| 证券 | 源 technical | v3 technical |
|---|---:|---:|
| SZ:002961 | 73.1 | **73.1** |
| SZ:300400 | 64.1 | **64.1** |
| SZ:301571 | 58.4 | **58.4** |

这说明：100 bar 技术窗口 + neutral mixed profile + 同一指标公式，已消除此前“reversion 画像导致技术分偏高”的差异。688766 仍因 QFQ 8/28 异常被 quarantine。

## 逐项对照

| 证券 | 源 signal | v3 signal | 源 macro/sector/fund/tech/future/total | v3 macro/sector/fund/tech/prob/total |
|---|---|---|---|---|
| SZ:002961 | watch | skip | 40 / 83 / 55 / 73.1 / 71.6 / 45.5 | 40 / 59.7 / 63 / 73.1 / 66.12 / 40.85 |
| SZ:300400 | watch | skip | 40 / 83 / 55 / 64.1 / 71.64 / 42.4 | 40 / 58.1 / 61 / 64.1 / 60.46 / 35.89 |
| SZ:301571 | watch | skip | 40 / 83 / 55 / 58.4 / 63.67 / 40.3 | 40 / 57.4 / 73 / 58.4 / 55.76 / 36.50 |
| SH:688766 | watch | skip | 40 / 93 / 60 / 68.2 / 64.15 / 49.0 | QFQ quarantine |

v3 最终 4 个 watch 与源 4 个 watch 不是同一组；三只对照股均因 `capacity:profile_limit:mixed` 被容量规则淘汰。

## 已解决 / 仍阻塞

### 已解决

- 源扫描参数版本：v3 使用 scan 561 的实际 `params`，不是 `funnel_params.json` 文件值。
- 技术窗口：100 bar。
- 画像：neutral mixed，技术分与源精确一致。
- volume_ratio：neutral，不再因 0.73 硬门拒绝。
- 流动性：全市场 30% 分位 1.5 亿。

### 仍阻塞

1. **sector 分差异最大**：源 83/83/93，v3 57-60。源 11-02 的板块评分/资金流输入不在 PostgreSQL `board_money_flow_snapshots`，无法直接读取；当前是成员 K 线 `amount_change` 聚合。
2. **fundamental 分差异**：源 55/55/60，v3 61/63/73。PE/PB/财务口径不同；北向/股息/换手/流通市值仍为 0。
3. **future_up/total 随之不同**，导致容量排序与最终 watch 集合不同。
4. **688766 QFQ 数据异常**：源快照 8/28 RAW/QFQ 13.9x；不能为 parity 放宽 quarantine。

## 结论

本轮已把**技术分与源对齐**，但尚未完成整策略 parity。剩余差异集中在**源 11-02 板块资金/评分、基本面估值口径**，这些输入在源 PostgreSQL 中不可直接取得；需要源侧板块流/估值快照或明确接受成员 K 线聚合口径。指标公式本身已由源公式测试和技术分逐项一致证明。
