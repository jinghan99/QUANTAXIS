# 缠论数据结构与表设计 v0.2

| 项 | 值 |
|---|---|
| 文档版本 | v0.2（D1–D6 已裁定） |
| 状态 | 设计定稿，**仍未执行**（建集合/建索引需单独授权） |
| 对应任务 | P0-02（数据契约）、P1-38/P1-39（快照与序列化）、P7-03（防前视） |
| 上位文档 | `doc/chan/01-spec-v0.1.md`、`doc/chan/00-plan-tasks-tests.md` |
| 裁定记录 | `doc/chan/03-decisions.md` |
| 数据库 | 复用 `192.168.1.35:27017` 的 `quantaxis` 库，**不新建数据库、不新建连接配置** |
| 重要 | 本文只做设计。**创建集合与索引属于写操作**，须按 `AGENTS.md` 第 0.1 节单独报告并授权后执行 |

---

## 0. 设计目标与约束

### 0.1 必须满足的四个能力

| 能力 | 来源 | 设计落点 |
|---|---|---|
| **as-of 查询**（某时刻看到的结构） | 防前视 P7-03 | 双时间字段 `dt_event` / `dt_confirm` |
| **可复现** | C-12.2 | `params_hash` + `algo_version` + `data_version` 进所有唯一键 |
| **可追溯** | C-4.6 最后一笔改写 | `revision` + `status=provisional/confirmed` |
| **多周期并存** | C-10 | `symbol + freq` 复合键 |

### 0.2 全局约定

| 约定 | 取值 |
|---|---|
| 证券身份 | `symbol = "SH600000"`（市场前缀 + 6 位代码），`market`、`code` 冗余存储便于查询 |
| 时间存储 | BSON `datetime`，统一 **UTC**；另存 `trade_date`（`"YYYY-MM-DD"`，Asia/Shanghai）便于按交易日聚合 |
| 价格类型 | `double`（行情本身是浮点）；**金额/费用**用 `Decimal128` |
| 字段命名 | `snake_case` |
| 频率枚举 | `1m/5m/15m/30m/60m/D/W/M` |
| 结构类型 | `fx/bi/xd/zs/trend` |
| 信号类型 | `B1/B2/B3/S1/S2/S3` |
| 状态 | `available/partial/degraded/unavailable/failed` |

### 0.3 三个版本字段（每个文档必带）

| 字段 | 含义 | 生成方式 |
|---|---|---|
| `params_hash` | 8 项口径 + 全部阈值（见规格 C-12.1） | SHA256 前 16 位 |
| `algo_version` | 代码版本 | git short sha |
| `data_version` | 数据集快照标识 | 数据批次 ID / 日期 |

> 查询时 **必须**带 `params_hash`，否则不同口径的结果会被混在一起。

### 0.4 幂等与写入原则

- 一律使用 `_id` 做 `update_one(..., upsert=True)`，**禁止“先查再插”**。
- `_id` 由内容哈希生成，保证同一对象重复计算不会产生重复文档。
- 批量写入使用 `bulk_write` + `ordered=False`，单批 ≤ 1000。
- 所有写入带 `calc_run_id`，便于按批次回滚（按 `calc_run_id` 删除即回滚）。

---

## 1. 集合总览

| 集合 | 粒度 | 用途 | 预估量级（单标的·10 年） |
|---|---|---|---|
| `chan_structure` | 一个结构对象一行 | 分型/笔/线段/中枢/走势 | 日线：分型 ~2k、笔 ~700、线段 ~200、中枢 ~60 |
| `chan_bar_state` | 一根 K 线一行 | 每 bar 的结构状态快照（即“指标数据表”） | 日线 2.4k；30m 1.2 万；5m 7 万；1m **约 58 万** |
| `chan_signal` | 一个买卖点一行 | 信号与生命周期 | 日线几十~几百 |

**存储结论**：`chan_bar_state` 只对 `D/30m/5m` 全量落库；`1m` 默认只落 `chan_structure` 与 `chan_signal`，`chan_bar_state` 按需生成或按日分桶（见 §6）。

---

## 2. `chan_structure`

### 2.1 字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `_id` | string | ✓ | `{symbol}:{freq}:{params_hash}:{kind}:{obj_uid}:{revision}` |
| `symbol` | string | ✓ | `SH600000` |
| `market` | string | ✓ | `SH/SZ/BJ` |
| `code` | string | ✓ | `600000` |
| `freq` | string | ✓ | 周期 |
| `kind` | string | ✓ | `fx/bi/xd/zs/trend` |
| `obj_uid` | string | ✓ | 结构对象 ID（同对象跨 revision 不变） |
| `parent_uid` | string | | 上级对象（如笔→线段、中枢→走势） |
| `revision` | int | ✓ | 从 0 开始，每次改写 +1 |
| `status` | string | ✓ | `provisional / confirmed / invalidated` |
| `dt_event` | datetime | ✓ | 该结构**在行情时间上**成立的时间（如笔的终点） |
| `dt_confirm` | datetime | ✓ | 算法**确认**它的时间（≥ `dt_event`） |
| `dt_write` | datetime | ✓ | 落库时间（UTC） |
| `sdt` / `edt` | datetime | ✓ | 起始/结束行情时间 |
| `trade_date` | string | | `edt` 对应交易日 |
| `price` | object | | 见 2.2 |
| `members` | object | | 见 2.3 |
| `metrics` | object | | 见 2.4 |
| `tags` | array\<string\> | | `gap_forced`、`long_merge`、`unresolved`、`pseudo` 等 |
| `params_hash` | string | ✓ | |
| `algo_version` | string | ✓ | |
| `data_version` | string | ✓ | |
| `calc_run_id` | string | ✓ | UUID |
| `schema_version` | int | ✓ | 当前 1 |

### 2.2 `price` 子文档（按 kind 取用）

```json
{
  "high": 12.34,
  "low": 11.90,
  "start": 11.95,
  "end": 12.30,
  "raw_start": 11.95,
  "raw_end": 12.30,
  "std_start": 11.90,
  "std_end": 12.34,
  "zs": {"zg": 12.20, "zd": 11.95, "zz": 12.075, "gg": 12.34, "dd": 11.90},
  "z_n": [12.05, 12.11, 12.03]
}
```

> `std_start/std_end` 对应规格 C-5.10 的线段标准化；`raw_*` 保留原始端点。

### 2.3 `members` 子文档

```json
{
  "fx": ["FX-00123", "FX-00124"],
  "bi": ["BI-00045", "BI-00046", "BI-00047"],
  "xd": ["XD-00012"],
  "zs": ["ZS-00003"],
  "seg_cnt": 5
}
```

### 2.4 `metrics` 子文档

```json
{
  "power_price": 0.39,
  "power_volume": 1250000.0,
  "snr": 0.62,
  "slope": 0.0041,
  "length": 9,
  "strength": 0.71,
  "strength_grade": "strong"
}
```

### 2.5 索引

| 索引 | 键 | 类型 | 用途 |
|---|---|---|---|
| `_id_` | `_id` | 唯一（默认） | 幂等 upsert |
| `idx_struct_query` | `{symbol:1, freq:1, params_hash:1, kind:1, sdt:1}` | 普通 | 按标的/周期/类型取序列 |
| `idx_struct_asof` | `{symbol:1, freq:1, params_hash:1, dt_confirm:1}` | 普通 | **as-of 查询**（`dt_confirm <= t`） |
| `idx_struct_uid` | `{obj_uid:1, revision:-1}` | 普通 | 取某对象最新版 |
| `idx_struct_status` | `{kind:1, status:1, dt_confirm:1}` | 普通 | 巡检未确认对象 |

### 2.6 典型查询

```javascript
// 1) 某标的某周期的全部已确认笔（as-of t）
db.chan_structure.find({
  symbol: "SH600000", freq: "D", params_hash: "a1b2c3d4e5f60718",
  kind: "bi", status: "confirmed", dt_confirm: { $lte: t }
}).sort({ sdt: 1 })

// 2) 某中枢的所有历史版本
db.chan_structure.find({ obj_uid: "ZS-00003" }).sort({ revision: -1 })

// 3) 某批次回滚
db.chan_structure.deleteMany({ calc_run_id: "run-20261109-001" })
```

---

## 3. `chan_bar_state`

> 这张表就是目标 G2 的“指标数据表格”：**一行 = 一根 K 线**，字段与图上元素一一对应。

### 3.1 字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `_id` | string | ✓ | `{symbol}:{freq}:{dt_epoch}` |
| `symbol` / `market` / `code` | string | ✓ | |
| `freq` | string | ✓ | |
| `dt` | datetime | ✓ | bar 结束时间（UTC） |
| `trade_date` | string | ✓ | `YYYY-MM-DD` |
| `bar` | object | ✓ | `{open, high, low, close, vol, amount}` |
| `flags` | object | | `{incomplete, is_suspended, limit_up, limit_down, zero_volume, has_ex_rights_gap}` |
| `fx` | object | | `{type: "G"/"D", strength: 0.72, grade: "strong"}` |
| `bi` | object | | `{uid, dir: 1/-1, seq, length, power, status}` |
| `xd` | object | | `{uid, dir, seq, status}` |
| `zs` | object | | `{uid, zg, zd, zz, gg, dd, seg_cnt}` |
| `trend` | object | | `{type: "盘整/上涨/下跌", level}` |
| `zs_pos` | string | | `above / inside / below` |
| `z_n` | double | | 最近一次监视器读数 |
| `bc` | object | | `{type, strength, c_area, b_area, a_area, estimated}` |
| `signals` | array | | `[{uid, type, grade}]` |
| `state` | string | ✓ | `available/partial/degraded` |
| `params_hash` / `algo_version` / `data_version` / `calc_run_id` / `schema_version` | | ✓ | |

### 3.2 索引

| 索引 | 键 | 类型 | 用途 |
|---|---|---|---|
| `_id_` | `_id` | 唯一 | 幂等 upsert |
| `idx_bar_query` | `{symbol:1, freq:1, dt:1}` | 唯一 | 主查询（按时间序列取表格） |
| `idx_bar_version` | `{symbol:1, freq:1, params_hash:1, dt:1}` | 普通 | 多口径并存 |
| `idx_bar_signals` | `{symbol:1, freq:1, "signals.type":1, dt:1}` | 普通 | 按信号类型筛选 |
| `idx_bar_trade_date` | `{trade_date:1, freq:1}` | 普通 | 按交易日批量导出 |

### 3.3 示例文档

```json
{
  "_id": "SH600000:D:1793491200000",
  "symbol": "SH600000", "market": "SH", "code": "600000", "freq": "D",
  "dt": "2026-11-06T07:00:00Z",
  "trade_date": "2026-11-06",
  "bar": {"open": 11.98, "high": 12.34, "low": 11.90, "close": 12.30, "vol": 88123400, "amount": 1.07e9},
  "flags": {"incomplete": false, "is_suspended": false, "limit_up": false, "limit_down": false},
  "fx": {"type": "G", "strength": 0.72, "grade": "strong"},
  "bi": {"uid": "BI-00045", "dir": 1, "seq": 45, "length": 9, "power": 0.39, "status": "confirmed"},
  "xd": {"uid": "XD-00012", "dir": 1, "seq": 12, "status": "confirmed"},
  "zs": {"uid": "ZS-00003", "zg": 12.20, "zd": 11.95, "zz": 12.075, "gg": 12.34, "dd": 11.90, "seg_cnt": 5},
  "trend": {"type": "上涨", "level": 1},
  "zs_pos": "above",
  "z_n": 12.11,
  "bc": {"type": "none", "strength": 0.0},
  "signals": [{"uid": "SIG-...", "type": "B3", "grade": "normal"}],
  "state": "available",
  "params_hash": "a1b2c3d4e5f60718",
  "algo_version": "9f3c2ab",
  "data_version": "ds-2026-11-06",
  "calc_run_id": "run-20261109-001",
  "schema_version": 1
}
```

### 3.4 写入顺序约束

1. 先写 `chan_structure`（结构本体）；
2. 再写 `chan_bar_state`（引用 `uid`）；
3. 最后写 `chan_signal`（引用结构与 `bar_state`）。

任一环节失败 → 整批 `calc_run_id` 标记失败，不写入半成品。

---

## 4. `chan_signal`

### 4.1 字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `_id` | string | ✓ | `hash(symbol, freq, type, dt_event, params_hash)` |
| `symbol` / `freq` / `market` / `code` | | ✓ | |
| `type` | string | ✓ | `B1/B2/B3/S1/S2/S3` |
| `level` | string | ✓ | 触发级别（freq 或递归级别） |
| `dt_event` | datetime | ✓ | 触发时间（信号所在 bar 的结束时间） |
| `dt_confirm` | datetime | ✓ | 确认时间（≥ `dt_event`） |
| `price_trigger` | double | ✓ | 触发价（该 bar 收盘或极值，需注明） |
| `price_invalidate` | double | ✓ | 失效价（规格 C-9.8） |
| `strength` | double | ✓ | 0~1 |
| `grade` | string | ✓ | `strong/normal/weak` |
| `confidence` | string | | `high/medium/low`（B1_weak 等） |
| `evidence` | object | ✓ | `{zs_uid, bi_uid, xd_uid, bc_uid, z_n, b2b3_overlap}` |
| `lifecycle` | array | ✓ | `[{state, dt, reason}]` |
| `status` | string | ✓ | `pending/confirmed/filled/invalidated/expired` |
| `params_hash` / `algo_version` / `data_version` / `calc_run_id` / `schema_version` | | ✓ | |

### 4.2 索引

| 索引 | 键 | 类型 | 用途 |
|---|---|---|---|
| `_id_` | `_id` | 唯一 | 幂等 |
| `idx_signal_query` | `{symbol:1, freq:1, params_hash:1, dt_confirm:1}` | 普通 | 按标的取信号 |
| `idx_signal_type` | `{type:1, status:1, dt_confirm:1}` | 普通 | 全局统计（各类型胜率） |
| `idx_signal_run` | `{calc_run_id:1}` | 普通 | 批次回滚 |

### 4.3 状态机与写入规则

```
pending ──确认条件成立──► confirmed ──成交──► filled
   │                          │
   └──越失效价──────────────► invalidated
                              └──超时(N根)──► expired
```

- `dt_confirm` 只在进入 `confirmed` 时写入，且必须 `>= dt_event`。
- 每次状态变化 push 一条 `lifecycle`，不覆盖旧状态。

---

## 5. 版本、幂等与回滚

### 5.1 `params_hash` 的计算范围

按规格 C-12.1，序列化以下内容后取 SHA256 前 16 位：

```
bi_mode, xd_mode, zs_mode, bc_basis, force_mode, adj_mode,
min_level, upgrade_by,
fx_strength_weights, signal_strength_weights,
bc_invalidate_n, z_n_max, pivot_overlap_strict
```

### 5.2 幂等键

| 集合 | `_id` 组成 | 说明 |
|---|---|---|
| `chan_structure` | `symbol:freq:params_hash:kind:obj_uid:revision` | revision 递增产生新文档（保留历史版本） |
| `chan_bar_state` | `symbol:freq:dt_epoch` | **注意**：不同 `params_hash` 会覆盖同一 `_id` |
| `chan_signal` | `hash(symbol,freq,type,dt_event,params_hash)` | 不同口径天然不同 ID |

> **`chan_bar_state` 的取舍**：把 `params_hash` 放进 `_id` 会导致同一根 bar 产生多份，存储翻倍。
> 方案：默认 `_id` 不含 `params_hash`，**同库只保留当前生效口径**；历史口径通过 `chan_structure` 的 `revision` 与 `calc_run_id` 追溯。
> 若需并行多口径对比，则启用 `chan_bar_state_v2`（`_id` 含 `params_hash`），单独授权。

### 5.3 回滚

```javascript
// 回滚某一批计算
db.chan_signal.deleteMany({ calc_run_id: "run-20261109-001" })
db.chan_bar_state.deleteMany({ calc_run_id: "run-20261109-001" })
db.chan_structure.deleteMany({ calc_run_id: "run-20261109-001" })
```

写入顺序的反序删除，避免悬空引用。

---

## 6. 存储估算与 1 分钟数据的处理

### 6.1 单标的年数据量（A 股约 240 交易日）

| 周期 | 每年 bar 数 | `chan_bar_state` 大小（约 600B/条） | 10 年 |
|---|---|---|---|
| D | 240 | 0.14 MB | 1.4 MB |
| 30m | 1,920 | 1.2 MB | 12 MB |
| 5m | 11,520 | 6.9 MB | 69 MB |
| 1m | 57,600 | 34.6 MB | **346 MB** |

5000 只股票 × 1 分钟 × 10 年 ≈ **1.7 TB**，不可行。因此：

### 6.2 三档策略

| 档 | 适用 | 做法 |
|---|---|---|
| **A（默认）** | 1m | 只落 `chan_structure` + `chan_signal`；`chan_bar_state` 按需实时生成，不落库 |
| **B** | 5m | 全量落库，保留最近 3 年 |
| **C** | 30m / D | 全量落库，保留 10 年 |

另设 `chan_bar_state_1m_daily` 分桶集合（`_id = symbol:freq:trade_date`，`rows` 为数组），仅在需要复盘某日 1 分钟明细时启用，**默认不建**。

### 6.3 清理与归档

- 不作为“按文件年龄删除”，而是按 `data_version` + 明确保留策略删除，且**删除前导出到归档集合/文件**。
- 任何清理动作需单独授权。

---

## 7. 与任务分解的对应关系

| 任务 | 本文落点 |
|---|---|
| P0-02 数据契约 | §0.2 全局约定 + §3.1 字段表 |
| P1-38 结构快照 | §2 双时间字段 + §2.5 `idx_struct_asof` |
| P1-39 序列化 | §2.2–2.4 子文档结构 + §3.3 示例 |
| P7-03 防前视 | `dt_confirm` 索引 + §2.6 as-of 查询 |
| P3-10 信号生命周期 | §4.3 状态机 |
| P7-04 可复现 | §5.1 `params_hash` 计算范围 |

---

## 8. 实施前置条件（未满足不得建集合）

| # | 前置 | 状态 |
|---|---|---|
| 1 | 规格的 10 个待决问题（Q1–Q10）完成裁定 | ✅ 已完成（2026-11-09，见 `03-decisions.md`） |
| 2 | `params_hash` 计算范围冻结 | ✅ 已完成（`01-spec` C-12.1） |
| 3 | 集合名与字段名评审通过（避免上线后改名） | 待确认 |
| 4 | 索引清单与预估容量确认 | 待确认 |
| 5 | 确认与现有集合无命名冲突 | 未核查 |
| 6 | 写入授权（建集合 + 建索引） | **未授权** |

> 在上述前置完成前，本文仅为设计稿。**不执行 `createCollection` / `createIndex` / 任何写入。**

---

## 9. 裁定结果（2026-11-09 生效）

| ID | 问题 | 裁定 | 落点 |
|---|---|---|---|
| D1 | `chan_bar_state` 是否含 `params_hash` 进 `_id` | **A 不含**（单口径生效；多口径另建集合） | §5.2 |
| D2 | 价格与金额的数值类型 | **A 价格 `double`，金额/费用 `Decimal128`** | §0.2 |
| D3 | 1 分钟是否全量落库 | **A 否** | §6.2 |
| D4 | `chan_structure` 是否保留全部 revision | **A 全保留** | §2.1 |
| D5 | 是否复用 `quantaxis` 库 | **A 复用**（`chan_` 前缀避冲突） | 文档头 |
| D6 | 结构与信号保留年限 | **A 10 年**（1m 除外） | §6.3 |

> 以上 6 条与 `01-spec-v0.1.md` 的 Q1–Q10 共同构成 v0.2 口径基线，任何变更需升版并重算 `params_hash`。

---

## 10. 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v0.1 | 2026-11-09 | 初稿：3 个集合、11 个自定义索引、双时间模型、存储三档策略、6 个待决问题 |
| v0.2 | 2026-11-09 | D1–D6 全部裁定并落地（§9）；标题去掉“草案” |
