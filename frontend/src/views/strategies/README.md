# 策略页面索引

策略页面统一放在 `views/strategies/<strategy_id>/`，`strategy_id` 与后端 `QAStrategy/<strategy_id>` 一致。每个策略目录必须包含：

```
<strategy_id>/
  README.md          # 职责、入口、数据来源、状态、验证
  <Strategy>View.vue # 主页面
  ...                # 该策略专属页面（运行详情、个股、模型等）
```

对应的 API 客户端放在 `src/api/strategies/<strategy_id>/index.ts`，策略专属组件放在 `src/components/strategies/<strategy_id>/`（当前尚无）。

| strategy_id | 页面 | 后端服务 |
| --- | --- | --- |
| `funnel` | 漏斗选股主页、扫描详情、个股行情、模型版本 | 主后端 18089 `/strategies/funnel/api/*` |
| `vpa` | VPA 量价研究 | 主后端 18089 `/vpa/api/*` |
| `chanvpa` | ChanVPA 策略（B2 + 四区块） | 主后端 18089 `/chanvpa/api/*` |
| `dragon` | 龙头战法（候选 + 四区块） | 主后端 18089 `/dragon/api/*` |

规则：

- 不得在通用 `views/` 下新增策略页面。
- 策略后端适配器统一注册在 `QUANTAXIS/QAWebServer/strategies/<strategy_id>.py`，由主后端挂载；不得新增策略端口或独立进程。
- 策略页面只能通过 `api/strategies/<strategy_id>/` 访问数据，不得直接 `fetch`。
- 策略页面共享通用组件与格式化工具，但不得复用另一个策略的组件。
- 新增策略时先建目录与 README，再接入 `router.ts` 与 `navigation.ts`。
