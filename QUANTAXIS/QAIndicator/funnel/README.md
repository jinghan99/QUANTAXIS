# 漏斗：指标与特征

## 职责与执行逻辑

`indicators.py` 保留源指标计算；`features.py` 实现真实模型训练使用的五特征与 t−1 移位。

输入为单证券、按已观察日期排序、明确单位的完整 QFQ 窗口；股票池、日期、质量由相应边界先验证。真实 ADX 和 5 日 volume_ratio 与源训练链一致；不在本层定义选股权重、信号或业务兜底。纯计算，无网络、数据库、模型加载或持久化。

主策略与跨模块链路见 [QAStrategy/funnel/README](../../QAStrategy/funnel/README.md)。

## 验证逻辑

同输入逐列对照源指标/因子公式，验证特征顺序与移位。指标计算通过不证明行情真实或策略有效。

在仓库根目录执行：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QAIndicator/funnel -t . -p "test_*.py"
```

2026-11-02 收尾：工作区 56 项漏斗测试及 16 项既有启动回归通过。先前 SH:600000 的 1,653 根真实窗口只读推理证据保留。预检已移除全库覆盖聚合，未测得指标为 null；真实 Chrome 扫描终态 unavailable/blocked、候选文档 0、业务未成功，模型组件 available。完整四层输入适配和实际评分仍未完成。各阶段边界、命令与原文证据见主策略 README 和 source_manifest.json。
