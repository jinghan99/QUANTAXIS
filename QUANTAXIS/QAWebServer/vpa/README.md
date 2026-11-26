# QAWebServer / VPA

## 职责、组件和执行链

策略web子页面及HTTP适配，不在Handler中读写库或计算策略。实际组件/入口：`handlers.py；vpa_routes(service, discovery, scanner)`。`GET /vpa/api/hot` 读取热门证券排序，`POST /vpa/api/views` 写入按日去重的查看回执；`GET /vpa/api/scans`、`GET /vpa/api/scans/latest` 读取全市场扫描批次与摘要（`timeframe=day|60min`），`POST /vpa/api/scans` 异步入队并返回 202；`POST /vpa/api/chart|preflight|analyze` 接受 `timeframe=day|60min`，60 分钟仅分析。以上都委托 `QASU/vpa/discovery.py`、`QASU/vpa/scan_repository.py` 与 `QAStrategy/vpa/scanner.py`，Handler 只做解析、参数校验和状态映射。`discovery`/`scanner` 未装配时返回 `503 unavailable`，不会伪造空列表或成功。

由QAStrategy/vpa明确装配，输入经既定契约进入本包，输出交给下游。[主README](../../QAStrategy/vpa/README.md)索引完整调用链、参数、API与运行命令；[PROGRESS](../../QAStrategy/vpa/PROGRESS.md)记录实际状态、失败及证据。

## 数据、异常和副作用

使用明确市场身份、来源/版本/可得时间；价格/金额CNY，股和百股手显式转换。QFQ用于结构、RAW用于成交估值，量额不复权。历史重建不能称为历史PIT。空数据、缺失、过期、异常或不支持的区间明确报错，不补数据或默认评分；取消与部分完成由策略任务记录，纯计算包不另起任务。

导入不创建账户/索引/任务。获取侧只读；保存侧显式initialize/admit/save会写研究记录；Web显式任务/证据提交才调用保存，预检/图表只读；账户/成交只修改研究实例，不连接网关。启动、初始化和真实写入需要对应授权；本批授权与执行情况见主进度。配置/凭据保留原权威位置，不按策略复制。

## 验证逻辑与可执行命令

仓库根目录执行：

```powershell
& 'C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe' -I -B -S -c "import sys,sysconfig,unittest; from pathlib import Path; sys.path[:0]=[sysconfig.get_path('purelib'),str(Path.cwd()),str(Path.cwd()/'QUANTAXIS/QAStrategy')]; r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.QAWebServer.vpa.test_api')); sys.exit(not r.wasSuccessful())"
```

对应测试覆盖正常、异常、空数据及边界契约；全链路与真实运行核验见主README。验收须检查本职责输出和下游真实读回/页面，不能用构造样本证明真实行情或收益。

2026-11-05：HTTP夹具测试通过，`chart` 响应已核验包含 `outlook.alerts`、`outlook.horizon_forecasts` 和 `outlook.probability`；概率为基准回退时明确返回 `no_validated_edge_base_rate`。历史 18093 真实HTTP/Mongo分析、回放、取消、幂等、导出及读回验收保留；18092旧进程、社区8080接入和生产部署未在本批执行。完整目标未完成项见PROGRESS；真实资金回测/历史PIT/实盘未验证。

2026-11-08：新增 `hot` / `views` 夹具测试（正常、参数越界、非法证券、视图回执），`test_api` 6 项通过；`chart` 响应新增 `security_name`、`security_source`、`latest_raw`、`snapshot_latest_date`。真实 18089 端点需重启后端并授权后再验收。

2026-11-09：新增 `scans` 端点与夹具测试（批次、最新摘要、单证券历史、提交 202、未知字段 400、未知批次 404）；真实 18089 已验证 `GET /vpa/api/scans`、`GET /vpa/api/scans/latest?sort=attention`、`POST /vpa/api/scans`；并发扫描返回 409。`chart` 返回 `snapshot_kind=canonical`，默认结束日跟随最新已收盘交易日。全市场扫描完成：`5579` 只、`failed=0`、`unavailable=1000`，批次与逐证券摘要可读回。
