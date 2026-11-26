# 采集任务（frontend）

## 职责

`#/collection` 提供两个明确分开的视图：

- **数据管理**：只读展示各行情级别在 MongoDB 中的保存情况（日线不复权/前复权、分钟/小时、周、月、年、指数日线）。
- **采集管理**：手动触发日线/周线/60/30/15/5/1 分钟 K 线、板块/基准/财务采集，查看任务流水、逐证券回执和失败修复。

自动定时任务只注册日线、周线和 60 分钟线；1/5/15/30 分钟线只允许在界面手动触发。`增量更新`只补缺失；`全量覆盖`按请求窗口替换该证券的数据并删除窗口内旧行。

采集流水不显示内部 `task_id`，统一显示中文任务名称：`周期采集 · 范围 · 模式`，例如“日线采集 · 全市场 · 增量更新”；修复任务前缀“自动修复 · ”。运行中行使用蓝色左侧强调与流动进度条，排队任务只显示静态条纹，终态不播放动画，并遵循 `prefers-reduced-motion`。任务名称规则位于 `src/shared/utils/collection.ts`，驾驶舱与采集页共用。

小时/分钟线的结束日期允许选择今天：只写入当前已经走完的 K 线，未完成的那一根会被明确排除，不会以“未收盘”为由拒绝整个请求。日线/周线仍要求结束日期不超过最近可能收盘日。

## 数据与接口

| 接口 | 用途 |
| --- | --- |
| `GET /data/collection/overview` | 各级别集合、记录数（估算）、证券数、日期范围、市场分布 |
| `GET /data/collection/tasks` | 最近采集任务 |
| `GET /data/collection/tasks/{id}/items` | 逐证券回执 |
| `POST /data/collection/tasks` | 发起采集 |
| `POST /data/collection/tasks/{id}/repair` | 自动修复失败证券 |

数据管理只读；采集管理提交只表示受理，最终状态以任务回执为准。分钟/周/月/年未采集时显示 `not_collected`，不回退日线或伪造覆盖。

“全部已采集证券”只发送 `scope: 'all'`，由后端从 `stock_list` 解析范围；只有“指定证券”才发送 `scope: 'specified'` 与显式 `securities` 列表。前端不得先调用 `/desk/universe` 拉取全市场再拼进请求体。

| 周期 | `period` | 集合 | 主键 |
| --- | --- | --- | --- |
| 日线 | `day` | `stock_day` / `stock_day_qfq` | `market, code, date` |
| 周线 | `week` | `stock_week` | `market, code, date` |
| 60 分钟 | `60min` | `stock_min`（`type=60min`） | `market, code, type, datetime` |
| 30/15/5/1 分钟 | `30min`/`15min`/`5min`/`1min` | `stock_min`（对应 `type`） | `market, code, type, datetime` |

## 验证

```bash
npm --prefix frontend test
npm --prefix frontend run build
python -m unittest tests.test_period_collection tests.test_daily_schedule
```

后端契约测试：`tests/test_period_collection.py`（周期/覆盖/scope）、`tests/test_daily_schedule.py`（自动任务只注册日/周/小时）、`tests/test_daily_collection.py`。

## 已知限制

- 大集合的记录数为 MongoDB 估算值；日线/前复权日期范围使用 `stock_list` 参考证券，避免无索引的全集合日期排序。
- 数据管理页不触发采集；切换回采集管理后才显示发起表单。
