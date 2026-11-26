# 板块资金采集与漏斗接入证据（2026-11-03）

## 采集

- 源：`sina`，显式选择，无自动 fallback。
- 端点：`MoneyFlow.ssl_bkzj_bk`；`fenlei=2` 行业、`fenlei=1` 概念。
- 最新回执：`bf_c0b45238653347a18eb01166026d3c9b`
- `observed_at`：`2026-11-03T03:35:44.639979+00:00`（上海 11:35，盘中）
- 原始行：200；规范化后唯一板块：194。
- `as_of_date`：2026-11-03（由实际采集时间得出）。
- `trade_date`：null；`trade_date_source=not_reported`（Sina 不返回权威交易日）；因此 `source_quality=partial`。
- 集合：`board_flow_runs`、`board_source_snapshots`、`board_flow_snapshots`。
- 同日重采回执 revision：5；前四次回执已标记 `superseded`。
- 新回执未包含的旧板块已标记 `active=false`，读取端只返回当前回执的 194 个板块。

## 评分与读回

- 公式：`50 + clamp(real_main_flow / 1e8 * 2.5, -25, 25)`。
- 读回示例：

| 板块 | 净流入（亿） | 板块分 |
|---|---:|---:|
| 光伏概念 | 31.45 | 75.0 |
| 风电 | 21.93 | 75.0 |
| 充电桩 | 9.15 | 72.87 |

- `is_proxy=false`；读取端校验 `source_quality`、`factor_version`、评分重算一致性和同一回执/同一观察时间。

## 漏斗接入验证

- `SourcePgFunnelInputs` 新增显式 `board_flow_mode`：
  - `snapshot`：只读 `board_flow_snapshots`；未匹配板块逐只 `InputUnavailable: board flow snapshot unavailable for board ...`，不回退成员 K 线聚合。
  - `member_aggregate`：保留源 parity 口径，需显式选择。
- 默认拒绝盘中板块资金快照；需显式 `--allow-intraday-board-flow`。
- 2026-11-02 snapshot 模式实跑：

```text
[scan] input unavailable: InputUnavailable: only 0 securities have complete inputs; 50 required;
first_skips=SZ:300308: InputUnavailable: board flow snapshot unavailable for board 'AI算力链';
SZ:300502: InputUnavailable: board flow snapshot unavailable for board 'AI算力链';
SZ:300750: InputUnavailable: board flow snapshot unavailable for board '锂电池概念'
```

这说明没有 11-02 真实板块资金时不会静默使用成员聚合。

- 2026-11-02 `member_aggregate` 模式有界 200 只扫描仍可运行，用于 parity 回归。

## 测试

- 全量：`Ran 269 tests ... OK (skipped=2)`。
- 新增覆盖：Sina 规范化、显式源选择、Mongo 幂等/回执 supersede、旧板块失活、最新回执读取、混合来源/回执/观察时间拒绝、`SectorInput` 真实板块分、缺失板块显式不可用、盘中快照拒绝。

## 待完成

- 2026-11-03 收盘后重采同一日期 Sina 快照（覆盖盘中数据），再跑全市场扫描。
- 当前源 PostgreSQL 最新交易日为 2026-11-02，11-03 行情尚未生成，端到端扫描需等待源行情更新。
- 源板块名与 Sina 板块名只做精确匹配；11-03 交集约 18 个。未匹配板块会显式跳过，后续需补采集口径或经审计的名称映射，不能用模糊匹配静默补齐。
