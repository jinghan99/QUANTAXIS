# QAFetch / VPA

## 职责、组件和执行链

只读行情、快照、官方日历及执行证据就绪检查。实际组件/入口：`inputs.py / calendar.py / resources/calendar_2026.json；MongoVPAInputs、calendar_window`。

由QAStrategy/vpa明确装配，输入经既定契约进入本包，输出交给下游。[主README](../../QAStrategy/vpa/README.md)索引完整调用链、参数、API与运行命令；[PROGRESS](../../QAStrategy/vpa/PROGRESS.md)记录实际状态、失败及证据。

## 数据、异常和副作用

使用明确市场身份、来源/版本/可得时间；价格/金额CNY，股和百股手显式转换。QFQ用于结构、RAW用于成交估值，量额不复权。历史重建不能称为历史PIT。空数据、缺失、过期、异常或不支持的区间明确报错，不补数据或默认评分；取消与部分完成由策略任务记录，纯计算包不另起任务。

导入不创建账户/索引/任务。获取侧只读；保存侧显式initialize/admit/save会写研究记录；Web显式任务/证据提交才调用保存，预检/图表只读；账户/成交只修改研究实例，不连接网关。启动、初始化和真实写入需要对应授权；本批授权与执行情况见主进度。配置/凭据保留原权威位置，不按策略复制。

## 验证逻辑与可执行命令

仓库根目录执行：

```powershell
& 'C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe' -I -B -S -c "import sys,sysconfig,unittest; from pathlib import Path; sys.path[:0]=[sysconfig.get_path('purelib'),str(Path.cwd()),str(Path.cwd()/'QUANTAXIS/QAStrategy')]; r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromName('tests.QAFetch.vpa.test_inputs')); sys.exit(not r.wasSuccessful())"
```

对应测试覆盖正常、异常、空数据及边界契约；全链路与真实运行核验见主README。验收须检查本职责输出和下游真实读回/页面，不能用构造样本证明真实行情或收益。

2026-11-02：6项全部通过；测试Cursor已补齐迭代器协议，正式读取逻辑未改变。两只真实股票各198根读取与覆盖通过，真实分析保存读回通过。原文见本地samples/vpa/2026-11-02/unit-tests-fixes-01.log及http-mongo-fixes-01.json；旧失败日志保留。完整目标未完成项见PROGRESS；生产部署/实盘/完整项目回归未验证。
