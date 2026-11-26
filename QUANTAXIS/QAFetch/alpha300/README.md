# QAFetch/alpha300 — Alpha300 日线读取与校验

## 职责

只读解析 Alpha300 数据集的日线分区，完成证券身份、OHLC、成交量/额和交易日期校验，
并转换为项目 `stock_day` 文档形状。不连接 MongoDB，不写入任何数据。

## 输入

- 根目录：`ALPHA300_ROOT` 环境变量，缺省 `/mnt/nfs/fn/workspace/LightGBM_Alpha300`。
- 分区：`1_kline_data/daily_unadjusted/dt=YYYYMMDD/data.parquet`。
- 列：`symbol,time,open,high,low,close,volume,amount`。
- 源单位：价格=元，`volume`=股，`amount`=万元（数据集 README 与实测一致）。

## 输出与转换

每条 parquet 行转换为一个 `stock_day` 文档：

| 字段 | 规则 |
|---|---|
| `market` / `code` / `security_id` | `000001.SZ` → `SZ` / `000001` / `SZ:000001` |
| `date` | 分区日期 `YYYY-MM-DD`，并校验行内 `time` 与分区一致 |
| `date_stamp` | Asia/Shanghai 当日 00:00 的 epoch 秒 |
| `open/high/low/close` | 元，保持源值 |
| `vol` | `volume / 100`（100 股/手），保留小数手；不做 TDX 式截断 |
| `amount` | `amount × 10000`（万元 → 元），保留 2 位小数 |
| `adjustment` | `raw` |
| `source` | `alpha300_kline_daily_unadjusted` |
| `units` | `{price: CNY, vol: '100-share lots', amount: CNY}` |
| `content_hash` | 核心字段规范化 JSON 的 SHA-256 |
| `source_file` / `fetched_at` | 来源分区路径 / 读取时间（UTC ISO） |

## 执行逻辑

1. `partitions(root, start, end)` 只列目录、不读数据，按日期过滤并校验 `data.parquet` 存在。
2. `read_partition(partition)` 读取 parquet；NFS 偶发 `Stale file handle`/`PermissionError`
   时最多重试 4 次（间隔 2 秒），仍失败则抛 `Alpha300Error`。
3. `normalize_frame` 校验：
   - 必需列缺失、空分区、无法解析或与分区不一致的 `time`；
   - 分区内重复证券、非法代码（必须六位 + `.SH/.SZ/.BJ`）；
   - 非有限值、非正价格、`high/low` 与 OHLC 矛盾、负成交量/额；
   - `volume` 与 `amount` 同时为 0 视为停牌占位，跳过并计数；
   - 全部被跳过时抛错，不产生空写入。
4. 输出 `PartitionRows(day, parquet, rows, skipped_suspended, fractional_lots)`，
   `rows` 按 `(market, code)` 排序。

## 边界与已知差异

- 数据集只有当前仍在上市的证券，**不含退市证券**；2016 年分区仅约 2300~2600 行，
  不能单独作为历史全市场股票池。
- 2016 年无北交所；BJ（920xxx）从 2023 年分区开始出现。
- TDX 采集的 `vol` 是向下取整的整数手；本读取器保留小数手（如 1448805.6），
  两者差异不超过 1 手/日。下游按 `vol × 100` 还原股数，数值无丢失。
- 不读取 `daily_forward` / `daily_backward` / `index_daily`。

## 副作用

本模块只导入标准库、pandas、pyarrow。**不要**通过 `import QUANTAXIS...` 加载：
包初始化会启动 QIFI/WebServer 并创建 MongoDB 索引。CLI 与测试均按文件路径加载。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest tests.QAFetch.test_alpha300_kline -v
```

覆盖：单位换算、证券身份、时间戳、停牌占位、非法 OHLC/NaN/负量、日期不一致、
重复证券、缺列、分区范围过滤与真实 parquet 读取。

## 状态

- 已实现：分区发现、读取重试、校验、单位换算、文档构造。
- 已验证：上述单元测试（合成数据 + 临时 parquet）。
- 未验证：全量 2623 个分区的真实读取（依赖 NFS 挂载恢复）。
