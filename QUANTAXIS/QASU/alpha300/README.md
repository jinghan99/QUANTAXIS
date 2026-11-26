# QASU/alpha300 — Alpha300 日线写入

## 职责

把 `QAFetch/alpha300` 产出的 `stock_day` 文档幂等写入 MongoDB，并给出逐日回执与
有界读回校验。**只插入缺失的 `(market, code, date)`，绝不覆盖已有文档。**

## 写入契约

- 目标集合：`stock_day`（唯一索引 `(market, code, date)`，生产库已存在）。
- 每个交易日：
  1. `existing_keys(day)` 通过 `date_1` 索引只取 `market/code`，得到已有键集合；
  2. 过滤掉已存在键，统计 `skipped_existing`；
  3. 按 `batch_size`（默认 2000）执行 `insert_many(ordered=False)`；
  4. 并发写入导致的重复键（`code=11000`）计入 `duplicate_race`，其余写错误直接失败；
  5. 读回最多 20 条本次待插入文档，比对 `close/vol/amount`；缺失或数值不符抛
     `WriterError`；
  6. 回执包含 `requested / skipped_existing / attempted / inserted /
     duplicate_race / sampled / day_count_before / day_count_after /
     count_consistent`。

`count_consistent` 仅作提示（并发行情任务可能改变当日总数），键级读回才是硬校验。

## 执行逻辑与异常

- 空文档列表 → `ValueError`，不写库。
- `find/count` 瞬时错误按 `retries` 重试；`insert_many` 不重试，失败即报错；
  重跑会把已插入键识别为 `skipped_existing`，因此可安全断点续跑。
- 目标集合不存在索引时不自动创建；缺唯一索引会让重复键保护失效，属部署前置条件。

## 幂等与回滚

- 重复执行同一批 → `inserted=0`、`skipped_existing=全部`。
- 需要回滚时只删除本批来源：
  `DELETE {"source": "alpha300_kline_daily_unadjusted", "date": {"$lt": "2020-01-01"}}`。
  该操作同样需要单独授权并先报告影响范围。

## 副作用

本模块只导入 pymongo。**不要**通过 `import QUANTAXIS...` 加载：包初始化会创建
QIFI/WebServer 索引。CLI 与测试按文件路径加载本模块。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest tests.QASU.test_alpha300_import -v
```

覆盖：已有行不被覆盖、缺失行插入、重复执行幂等、读回不符报错、空批次拒绝。

## 状态

- 已实现：只插入写入、逐日回执、20 条抽样读回、幂等续跑。
- 已验证：mongomock 单元测试。
- 未验证：对 192.168.1.35 生产库的实际写入（需单独授权，且在行情采集任务结束后执行）。
