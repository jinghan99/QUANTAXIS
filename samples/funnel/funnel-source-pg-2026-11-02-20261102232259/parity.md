# 2026-11-02 全市场扫描 vs 源策略

## 执行条件

- run_id: `funnel-source-pg-2026-11-02-20261102232259`
- 股票池：源库全市场成交额排序，4,808 只进入评估，4,807 个候选
- 参数：`parameters_source_scan_561.json`（源 scan 561 实际参数）
- 技术窗口 100，最低 bar 30，`profile_mode=neutral`，`volume_ratio_mode=neutral`
- 流动性下限：全市场 1.5 亿
- 成员快照：2026-10-30
- 板块评分：11-02 成员 `amount_change` 聚合

## 结果

- QUANTAXIS：`0 buy / 4 watch / 4,803 skip`，状态 `partial`，质量检查 ok
- 源策略 scan 561：`0 buy / 4 watch`，状态 `degraded_success`

两边 watch 数量相同（4），但不是同一组。

QUANTAXIS watch：

| 代码 | 名称 | 板块 | total | potential |
|---|---|---|---:|---:|
| SZ:301377 | 鼎泰高科 | 工业母机 | 43.36 | 69.14 |
| SZ:001389 | 广合科技 | 安防 | 40.40 | 68.75 |
| SZ:000716 | 黑芝麻 | 粮食概念 | 45.17 | 69.18 |
| SH:600369 | 西南证券 | 券商概念 | 41.12 | 68.80 |

源 watch：

| 代码 | 名称 | 源 sector | 源 fund | 源 tech | 源 total |
|---|---|---|---:|---:|---:|---:|
| SH:688766 | 普冉股份 | 93 | 60 | 68.2 | 49.0 |
| SZ:002961 | 瑞达期货 | 83 | 55 | 73.1 | 45.5 |
| SZ:300400 | 劲拓股份 | 83 | 55 | 64.1 | 42.4 |
| SZ:301571 | 国科天成 | 83 | 55 | 58.4 | 40.3 |

## 逐项

| 证券 | QUANTAXIS | 源 | 差异 |
|---|---|---|---|
| SH:688766 | skip，QFQ quarantine | watch | QFQ 8/28 13.9x 异常；混合 v1/v1_rebuild |
| SZ:002961 | skip，已评分：sector 59.7 / fund 63 / tech 73.1 / total 40.85 / potential 66.88 | watch 45.5 | technical 完全一致；sector 低 23.3，fund 高 8；`capacity:profile_limit:mixed` |
| SZ:300400 | skip，已评分：sector 58.1 / fund 61 / tech 64.1 / total 35.89 / potential 63.76 | watch 42.4 | technical 完全一致；sector 低 24.9，fund 高 6；容量淘汰 |
| SZ:301571 | skip，已评分：sector 57.4 / fund 73 / tech 58.4 / total 36.50 / potential 64.64 | watch 40.3 | technical 完全一致；sector 低 25.6，fund 高 18；容量淘汰 |

## 结论

- 全市场扫描已跑通，候选数和 watch 数量与源一致（4,807/4），技术分逐项一致。
- 最终 watch 集合不同，直接原因是 **sector 分 57-60 vs 源 83-93**，其次是 fundamental 分和容量排序。
- 源 11-02 板块资金/评分不在 PostgreSQL 可读表中；当前只能用成员 K 线聚合。严格 parity 需要源 11-02 板块流/评分快照或明确接受该聚合口径。
- 688766 的 QFQ 数据异常仍需源侧修复/版本说明。
