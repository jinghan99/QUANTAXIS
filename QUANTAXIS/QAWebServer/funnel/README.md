# 漏斗：接口与页面

## 职责与执行逻辑

`handlers.py` 提供 /strategies/funnel 页面及 api/defaults、preflight、runs、运行详情、candidates、cancel；页面资源位于 web/index.html。

接口仅校验请求、在受控 executor 调用注入管理器并映射 HTTP/业务状态。POST 接收不等于业务成功；缺失和未实现显示 unavailable/unsupported，正常无候选单独显示。GET 不取消任务。错误保留原文，缺失数值显示 -。页面不触发交易。

主策略与跨模块链路见 [QAStrategy/funnel/README](../../QAStrategy/funnel/README.md)。

## 验证逻辑

覆盖页面、参数/JSON 错误、404、405、分页上限、202 与最终业务状态。真实 Chrome 点击后须核对终态、MongoDB 读回及界面一致；浏览器观察不能替代完整因子/策略验证。

在仓库根目录执行：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QAWebServer/funnel -t . -p "test_*.py"
```

2026-11-02 收尾：工作区 56 项漏斗测试及 16 项既有启动回归通过。先前 SH:600000 的 1,653 根真实窗口只读推理证据保留。预检已移除全库覆盖聚合，未测得指标为 null；真实 Chrome 扫描终态 unavailable/blocked、候选文档 0、业务未成功，模型组件 available。完整四层输入适配和实际评分仍未完成。各阶段边界、命令与原文证据见主策略 README 和 source_manifest.json。

failed/cancelled/unavailable/unsupported 的候选数显示 -，空态说明执行失败、取消或数据不足；已有中间行注明仅供排查。completed/partial 才统计保存结果中的通过候选，partial 使用独立提示。默认建议日期未经交易日历认证；指定验收日期须人工明确设置。
