---
name: quantaxis-strategy
description: 当新增、迁移或修改 QUANTAXIS 策略（QAStrategy/QAFetch/QASU/QAData/QAIndicator/QAWebServer 下的 strategy_id 子包）时使用；规定目录组织、README 四段、T+1/整手/涨跌停与 PIT 口径、测试落点和验证顺序。
whenToUse: 用户要求实现/迁移/调整策略规则、回测、评分、信号或策略页面数据契约时；不用于纯环境启动（quantaxis-dev）和提交推送（quantaxis-git）。
---

# QUANTAXIS 策略开发

## 组织方式

- 策略专属组件按 `QUANTAXIS/<职责模块>/<strategy_id>/` 组织；同一策略在不同模块使用一致的 `strategy_id`。
- 职责边界：`QAFetch` 读取与来源；`QASU` 写入与幂等；`QAData` 结构与复权；`QAIndicator` 指标与因子；`QAStrategy` 股票池、评分、过滤、风控、排序、编排；`QIFI` 账户与订单；`QAWebServer` HTTP 适配。
- 不建空包，不为目录对称复制共享能力；启动脚本、`samples` 不作为策略组件的长期落点。

## 每个策略子包必须有 README

四段：职责与入口；执行逻辑（输入 → 处理 → 输出，异常/空数据/过期/取消/部分完成）；验证逻辑（可执行命令、正常/异常/边界用例、证据位置、已实现/未实现）；约束与已知近似。

## 口径硬约束

- 只做多、整手、次日开盘成交；T+1：当日买入不可卖；涨停不买、跌停不卖、停牌按已确认规则顺延。
- 信号在 `t` 收盘产生、`t+1` 开盘成交；PIT：只能使用决策时点已知的数据，标签在未来窗口计算。
- QFQ 记录原始行情、除权事件、计算方法、锚点与版本；禁止 RAW 冒充 QFQ 或对已复权数据二次复权。
- 缺失、过期、不支持返回 `unavailable` / `partial` / `degraded`，不得用默认值、常数、相近替代或旧缓存伪造。
- 选股运行不得隐式创建交易账户、接交易网关或下单；研究、回测、模拟、实盘分别授权。

## 测试与验证

- 落点：`tests/<模块>/<strategy_id>/test_*.py`，unittest 类 + 中文 docstring；策略层测试用 `_bootstrap.py` 规避顶层 import 连库。
- 覆盖：T+1、整手、涨跌停、空数据、边界、幂等、日期与单位。
- 顺序：规则与输入契约 → 同输入同参数计算对照 → 真实数据运行 → 读回证据。计算测试不能替代完整链路。

## 参考实现

- 单标的闭环：`QUANTAXIS/QAStrategy/chan/`（README、backtest、broker、kernel）
- 共享撮合内核：`QUANTAXIS/QAStrategy/chan/kernel.py` 的 `MatchState.execute_day`
- 规则全文：仓库 `AGENTS.md` 第 4、5、6、7 节
