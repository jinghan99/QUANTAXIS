# 漏斗：研究记录保存

## 职责与执行逻辑

`repository.py` 保存 funnel_scan_runs 与 funnel_scan_candidates；构造只保存连接引用，initialize 才显式建立索引。

使用已配置共享 quantaxis 库，仅写 dev/research 记录。运行以 run_id 标识，候选以 run_id+security_id 唯一。active_key 唯一约束防止并发活动运行，候选原子 setOnInsert；终态释放活动键，保留历史。不得写 stock_day、财务或真实账户。写入前须取得对应授权；读取有 15 秒超时。

主策略与跨模块链路见 [QAStrategy/funnel/README](../../QAStrategy/funnel/README.md)。

## 验证逻辑

覆盖显式初始化、冲突不覆盖、原子候选写入、终态释放与超时。mock 只验证契约；实际写入必须由浏览器/HTTP 运行后对 MongoDB 记录和索引读回证明。

在仓库根目录执行：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QASU/funnel -t . -p "test_*.py"
```

2026-11-02 收尾：工作区 56 项漏斗测试及 16 项既有启动回归通过。先前 SH:600000 的 1,653 根真实窗口只读推理证据保留。预检已移除全库覆盖聚合，未测得指标为 null；真实 Chrome 扫描终态 unavailable/blocked、候选文档 0、业务未成功，模型组件 available。完整四层输入适配和实际评分仍未完成。各阶段边界、命令与原文证据见主策略 README 和 source_manifest.json。
