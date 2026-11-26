# 2026-11-02 全市场 v4 扫描 vs 源策略

## 执行条件

- run_id: `funnel-source-pg-2026-11-02-20261103075148`
- 股票池：4,808 只进入评估，4,807 个候选
- 参数：`parameters_source_scan_561.json`（源 scan 561 实际参数）
- 技术窗口 100，最低 bar 30，`profile_mode=neutral`
- `volume_ratio_mode=neutral`
- `fundamental_mode=source_missing`（复现源扫描缺失财务指标）
- 流动性下限 1.5 亿
- 成员快照 2026-10-30；板块评分为 11-02 成员 `amount_change` 聚合

## 结果

- QUANTAXIS：`0 buy / 4 watch / 4,803 skip`，`partial`，质量检查 ok
- 源策略 scan 561：`0 buy / 4 watch`，`degraded_success`

**两边 watch 数量相同（4），但不是同一组。**

QUANTAXIS watch：

| 代码 | 名称 | 板块 | total | sector | fund | tech | prob |
|---|---|---|---:|---:|---:|---:|---:|
| SZ:002126 | 银轮股份 | AI算力链 | 40.91 | 53.7 | 60 | 76.0 | 73.65 |
| SH:601881 | 中国银河 | 券商概念 | 41.42 | 76.0 | 60 | 62.6 | 58.59 |
| SH:600331 | 宏达股份 | 参股期货 | 36.29 | 72.4 | 55 | 56.9 | 55.61 |
| SH:600369 | 西南证券 | 券商概念 | 36.31 | 74.8 | 55 | 50.5 | 55.16 |

源 watch：

| 代码 | 名称 | 源 sector | 源 fund | 源 tech | 源 total |
|---|---|---|---:|---:|---:|---:|
| SH:688766 | 普冉股份 | 93 | 60 | 68.2 | 49.0 |
| SZ:002961 | 瑞达期货 | 83 | 55 | 73.1 | 45.5 |
| SZ:300400 | 劲拓股份 | 83 | 55 | 64.1 | 42.4 |
| SZ:301571 | 国科天成 | 83 | 55 | 58.4 | 40.3 |

## 源 watch 逐项

| 证券 | QUANTAXIS | 源 | 差异 |
|---|---|---|---|
| SH:688766 | skip，QFQ quarantine | watch | QFQ 8/28 13.9x；混合 v1/v1_rebuild |
| SZ:002961 | skip，sector 59.7 / fund 55 / tech **73.1** / total 36.94 | watch 45.5 | technical/fund 一致；sector 低 23.3；`capacity:profile_limit:mixed` |
| SZ:300400 | skip，sector 58.1 / fund 55 / tech **64.1** / total 34.83 | watch 42.4 | technical/fund 一致；sector 低 24.9；容量淘汰 |
| SZ:301571 | skip，sector 57.4 / fund 55 / tech **58.4** / total 33.31 | watch 40.3 | technical/fund 一致；sector 低 25.6；容量淘汰 |

## 结论

- 全市场 4,807 只已跑通，watch 数量与源同为 4。
- 技术分与 fundamental（source_missing）已逐项对齐源扫描。
- 最终 watch 集合不同，直接原因是 **sector 57–60 vs 源 83–93**，导致 total 和容量排序不同。
- 688766 的 QFQ 数据异常仍阻断。
- 严格 parity 需要源 11-02 板块资金/评分快照，或明确接受成员 K 线聚合口径。
