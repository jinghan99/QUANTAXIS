# 漏斗：输入与模型读取

## 职责与执行逻辑

`inputs.py` 提供有界 MongoDB 存储/PIT 预检和单证券完成快照读取；`model.py` 读取冻结工件/清单，校验模型与特征哈希、运行库及原生加载能力。完整四层输入 load 尚未实现，预检如实报告此缺口。

读取当前配置的 quantaxis 库 stock_day、stock_day_qfq、market_data_task_items 等；普通查询上限 15 秒。只读、不采集、不初始化索引。每份窗口必须来自该证券的完成回执，包含明确 snapshot_id、日期窗口、RAW/除权版本和来源。模型就绪不等于当日全因子就绪。

主策略与跨模块链路见 [QAStrategy/funnel/README](../../QAStrategy/funnel/README.md)。

## 验证逻辑

验证哈希损坏、版本/特征不一致和真实运行库加载。单证券窗口须按回执读回并交给数据层校验，不能将分组行数当作交易日历完整性。

在仓库根目录执行：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QAFetch/funnel -t . -p "test_*.py"
```

2026-11-02 收尾：工作区 56 项漏斗测试及 16 项既有启动回归通过。先前 SH:600000 的 1,653 根真实窗口只读推理证据保留。预检已移除全库覆盖聚合，未测得指标为 null；真实 Chrome 扫描终态 unavailable/blocked、候选文档 0、业务未成功，模型组件 available。完整四层输入适配和实际评分仍未完成。各阶段边界、命令与原文证据见主策略 README 和 source_manifest.json。

完整输入 load 尚未实现，预检不再扫描全部行情来统计覆盖。返回的四项覆盖指标为 null，元数据存储计数仍有 15 秒超时；缺模型、缺集合或未实现组件均保持明确状态，读取错误不会转成正常空数据。
