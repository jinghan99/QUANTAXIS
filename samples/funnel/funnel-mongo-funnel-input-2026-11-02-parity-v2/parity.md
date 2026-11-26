# 2026-11-02 source-window parity attempt (v2)

## 执行条件

- snapshot_id: `funnel-input-2026-11-02-parity-v2`
- run_id: `mongo-funnel-input-2026-11-02-parity-v2`
- 股票池：成交额前 500 + 4 只源 watch，493 只
- 流动性下限：全市场 30% 分位 = 1.5 亿
- 技术窗口：100 根（对齐源 `load_daily_bars_batch(days=100)`）
- 最低技术 bar：30（对齐源 `MIN_TECHNICAL_BAR_COUNT`）
- 成交量比：`neutral=1.0`（对齐源缺失 `flow_data` 时的默认口径）
- 参数：`qa_funnel_source_parity_v1`

## 同股结果

| 证券 | 源 | QUANTAXIS v2 | 结论 |
|---|---|---|---|
| SH:688766 | watch 49.0 | skip，无分数 | QFQ 2026-08-28 13.9x 异常，quarantine |
| SZ:002961 | watch 45.5 | skip，已评分 | macro 40 / sector 59.7 / fund 63 / tech 90.7 / total 42.688 / prob 67.36 / potential 68.25；`capacity:profile_limit:reversion` |
| SZ:300400 | watch 42.4 | skip，已评分 | macro 40 / sector 58.1 / fund 61 / tech 82.1 / total 40.141 / prob 61.76 / potential 65.17；`capacity:profile_limit:reversion` |
| SZ:301571 | watch 40.3 | skip，已评分 | macro 40 / sector 57.4 / fund 73 / tech 66.1 / total 39.551 / prob 55.62 / potential 65.07；`capacity:profile_limit:reversion` |

## 已解决

- 全市场流动性下限：002961/300400/301571 不再因样本金额下限被拒。
- `volume_ratio`：002961 不再因 0.73 被硬门拒绝，已进入评分。
- 技术窗口：从 200 改为 100，技术分与源更接近；300400 从 77.1→82.1，301571 从 68.9→66.1。

## 仍不一致

1. **画像仍为 reversion，源为 mixed**。源 `_run_scan` 有 `cached_tech_evals`/画像缓存路径；当前实现明确不使用缓存，按 100 根 bar 实时计算。画像不同导致 `profile_limit` 容量淘汰，信号从 watch 变 skip。
2. **技术分仍高于源**。源 11-02 扫描的 `cached_tech_evals` 可能复用了更早的技术快照（source summary 显示 4,851 只、扫描耗时约 74 分钟，存在缓存命中），当前是实时计算。
3. **688766 QFQ 数据异常**：源快照 8/28 RAW 30.89、QFQ 30.31，前后日为 429/421；这是数据版本问题，不能为 parity 放宽 quarantine。
4. 板块评分、PE/PB、XGB 来源仍不同。

## 结论

v2 解决了流动性和 volume_ratio，但**画像缓存差异**是当前 parity 的主要阻塞。要完成严格 parity，需要源侧 `cached_tech_evals`/`STOCK_PROFILES_PATH` 的只读快照，或明确接受“当前实时画像”与源缓存画像的差异。不能用源信号反推画像来伪造一致。

## 证据

- `result.json`（493 candidates, 0 buy, 40 watch）
- `snapshot_id=funnel-input-2026-11-02-parity-v2`
- 代码：`funnel.py` 的 `technical_window`/`technical_minimum_bars`，`source_pg_adapter.py` 的 `volume_ratio_mode=neutral`
