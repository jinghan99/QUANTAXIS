# QASU / VPA

## 职责、组件和执行链

显式研究集合/索引、准入、幂等、保存和读回。实际组件/入口：`repository.py；ResearchRepository`、`discovery.py；DiscoveryRepository`、`scan_repository.py；ScanRepository`。日历是项目级基础数据，写入在 `QUANTAXIS/QASU/trading_calendar.py`，不属于 VPA 独占。连续前复权快照维护在项目级 `QASU/qfq_canonical.py`，属于行情保存职责，不复制到 VPA。

`scan_repository.py` 保存每日/60 分钟全市场扫描：`vpa_daily_scan_runs`（批次状态/进度/耗时/失败原因，含 `timeframe`）、`vpa_daily_scans`（日线，`environment+security_id+as_of_date` 唯一）与 `vpa_intraday_scans`（小时线，`environment+security_id+as_of_date+bar_time` 唯一）。只写扫描回执，不写行情、不创建账户或订单；扫描结果 `production_eligible=false`，不是推荐。小时线条目包含 `bar_time`、`price_basis=daily_qfq_factor_applied`，且概率字段为空，避免把日线概率错标到小时线。

`discovery.py` 只负责 VPA 页面导航数据：`vpa_security_views` 记录按日去重的查看回执（`environment/security_id/view_date` 唯一索引，另有 `environment/view_date` 索引），`hot_securities` 只读聚合 `account_operations` 的持仓操作与查看次数并给出可解释排序。它不写行情、不写研究运行，也不修改 `account_operations`；持仓操作缺 `security_id` 的旧记录不纳入统计。

由QAStrategy/vpa明确装配，输入经既定契约进入本包，输出交给下游。[主README](../../QAStrategy/vpa/README.md)索引完整调用链、参数、API与运行命令；[PROGRESS](../../QAStrategy/vpa/PROGRESS.md)记录实际状态、失败及证据。

## 数据、异常和副作用

使用明确市场身份、来源/版本/可得时间；价格/金额CNY，股和百股手显式转换。QFQ用于结构、RAW用于成交估值，量额不复权。历史重建不能称为历史PIT。空数据、缺失、过期、异常或不支持的区间明确报错，不补数据或默认评分；取消与部分完成由策略任务记录，纯计算包不另起任务。

导入不创建账户/索引/任务。获取侧只读；保存侧显式initialize/admit/save会写研究记录；Web显式任务/证据提交才调用保存，预检/图表只读；账户/成交只修改研究实例，不连接网关。启动、初始化和真实写入需要对应授权；本批授权与执行情况见主进度。配置/凭据保留原权威位置，不按策略复制。

查看回执由 `POST /vpa/api/views` 显式触发，按 Asia/Shanghai 日期分桶累加 `view_count`，重复加载同一证券同一天只累加不重复插入；`hot_securities` 的分数为 `3×ln(1+持仓操作) + ln(1+查看次数) + 近7日2分/近30日1分`，同分按最近活动时间、再按代码排序，并明确声明“研究快捷入口，不是推荐”。

项目级日历集合：`trading_calendar_days`（environment/market/date 唯一索引）保存每个交易日；`trading_calendar_snapshots`（environment/year 唯一索引）保存逐年来源、官方休市区间、校验、内容哈希和可用时间。全量迁移会清理失效日期；每日 08:35 增量任务只 upsert 最近45天并重建受影响年份元数据，不删除历史。写入后校验 SH/SZ 数量、首尾日期和年份哈希。

## 验证逻辑与可执行命令

仓库根目录执行：

```powershell
& 'C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe' -I -B -S -c "import sys,sysconfig,unittest; from pathlib import Path; sys.path[:0]=[sysconfig.get_path('purelib'),str(Path.cwd()),str(Path.cwd()/'QUANTAXIS/QAStrategy')]; r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(['tests.QASU.vpa.test_repository','tests.QASU.vpa.test_discovery','tests.QASU.vpa.test_scan_repository'])); sys.exit(not r.wasSuccessful())"
```

对应测试覆盖正常、异常、空数据及边界契约；全链路与真实运行核验见主README。验收须检查本职责输出和下游真实读回/页面，不能用构造样本证明真实行情或收益。

来源content_hash在写入边界归一化为source_content_hash；记录content_hash取归一化payload的SHA256。调用方输入不修改，重复写入保留captured_at；两个来源哈希冲突或读回不符即失败。无来源哈希的execution输入保持既有指纹语义；不迁移旧记录。

2026-11-05：研究仓库6项通过；日历全量迁移实际写入 `trading_calendar_days` 8797个交易日 × SH/SZ（1990-12-19–2026-12-31）及37个年度快照，读回数量/首尾日期/年份哈希一致。每日增量任务已注册为 `trading_calendar_daily`（工作日08:35 Asia/Shanghai），只 upsert 最近45天并重建受影响年份元数据。完整目标未完成项见PROGRESS；生产部署/实盘/完整项目回归未验证。

2026-11-08：新增 `test_discovery` 纯函数测试（评分权重、活跃度加成、合并排序、同分稳定、上海时区日期），与 `test_repository` 合计通过；`vpa_security_views` 索引与真实读写回执尚未在运行中的后端验证，需重启并授权后执行。

2026-11-09：`vpa_security_views` 真实读写已验证（同日重复写入 `view_count=1→2`）；`qfq_canonical` 5 项与 `test_scan_repository` 3 项通过；全市场 canonical 回填 `5579/5579`、失败 `0`、`7,985,439` 行，二次同步 `5579` 全部 `skipped`。`vpa_daily_scan_runs` / `vpa_daily_scans` 全市场扫描完成：`total=5579`、`succeeded=4579`（completed 3908 + partial 671）、`unavailable=1000`、`failed=0`，逐条保留不可用原因。

2026-11-09 60 分钟：`vpa_intraday_scans` 新增独立唯一键（含 `bar_time`），`ScanRepository` 测试覆盖日线/小时线隔离；真实 60 分钟扫描 `e40b7a58...` 3/3 成功，未覆盖日线摘要。`stock_min` 采集单位修正为分钟级 `shares`（TDX 60 分钟 vol 本身为股数），并新增 `(type, security_id)`、`(type, date)` 索引。
