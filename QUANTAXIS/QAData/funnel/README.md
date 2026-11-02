# 漏斗：数据规范化

## 职责与执行逻辑

`normalize.py` 将已存 RAW/QFQ 窗口转成策略标准 DataFrame 与来源元信息；不重新复权。

必须核对完整 RAW 窗口哈希、逐行内容哈希、QFQ 原始窗口版本、除权版本、锚点、身份和日期顺序。只接受已实证的 CNY 与 100-share lots 声明：vol 乘 100 得股数，amount 保持元；不按量级猜单位。复权价格需与 RAW×adj 一致，量额保持原口径。无数据库/文件写入，日历覆盖不由本组件推断。

主策略与跨模块链路见 [QAStrategy/funnel/README](../../QAStrategy/funnel/README.md)。

## 验证逻辑

覆盖真实字段契约、哈希与窗口不一致、缺单位、错身份、乱序/部分窗口。构造样本不证明实际数据覆盖。

在仓库根目录执行：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QAData/funnel -t . -p "test_*.py"
```

2026-11-02 收尾：工作区 56 项漏斗测试及 16 项既有启动回归通过。先前 SH:600000 的 1,653 根真实窗口只读推理证据保留。预检已移除全库覆盖聚合，未测得指标为 null；真实 Chrome 扫描终态 unavailable/blocked、候选文档 0、业务未成功，模型组件 available。完整四层输入适配和实际评分仍未完成。各阶段边界、命令与原文证据见主策略 README 和 source_manifest.json。
