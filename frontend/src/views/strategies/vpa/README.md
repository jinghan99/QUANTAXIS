# VPA 量价研究（frontend）

## 职责

统一前端内的 VPA 研究页面：加载真实行情快照、展示量价图谱、逐根回放、量价事件、事件提醒、书中形态、多周期校验、后续涨跌概率与特征，并可提交分析/回放/资金回测运行。信号、概率和回测结论仍由后端 `QAStrategy/vpa` 产出，页面不重新解释行情。

## 入口

| 路由 | 文件 | 说明 |
| --- | --- | --- |
| `#/strategies/vpa` | `VpaView.vue` | 表单、证券基础信息、热门股票、全市场日线扫描、K 线、回放、提醒、概率表、事件、特征、运行列表 |

API：`src/api/strategies/vpa/index.ts`；热门卡片：`src/components/strategies/vpa/HotSecuritiesCard.vue`；扫描卡片：`src/components/strategies/vpa/DailyScanCard.vue`。

## 数据来源与契约

- 服务：主后端 `http://127.0.0.1:18089` 的 `/vpa/api/*`；开发由 Vite 代理，生产由 Nginx 代理。
- `GET /vpa/api/defaults`：默认证券、日期、参数版本、费率策略、`security_name` 与 `latest_raw`。
- `POST /vpa/api/chart`，请求 `{security_id, start_date, end_date, mode}`；响应包含 `bars`、`analysis.{status,outlook,features,structure,events}`、`snapshot_id`、`security_name`、`security_source`、`latest_raw`、`snapshot_latest_date`、`historical_pit_verified`。
- 首屏采用两阶段加载：`POST /vpa/api/chart` 携带 `include_analysis:false` 先取 K 线与指标（约 0.3–0.5s），再用 `POST /vpa/api/analysis` 取分析；失败时保留 K 线并提供“重试分析”。服务端按证券/快照/内容哈希/参数/代码版本做进程内 LRU，重复进入同一视图的分析约 0.3s；首次分析仍为完整全历史计算。
- `GET /vpa/api/hot?limit=10&window_days=90`：按持仓操作与查看记录排序的快捷入口；`status=unavailable` 表示暂无样本。
- `POST /vpa/api/views` `{security_id}`：图表成功加载后记录一次查看（同日累加），失败不阻塞研究页面。
- `GET /vpa/api/scans?limit=10`：最近扫描批次；`GET /vpa/api/scans/latest?limit=50&as_of=&status=`：最新每证券摘要；`GET /vpa/api/scans?security=SH:601899`：单证券历史。
- `POST /vpa/api/scans`：提交全市场扫描，返回 `202 + run_id`；页面“立即扫描”需二次确认。
- `analysis.outlook.alerts`：近期事件提醒，含严重度、方向、触发/失效价、关联事件与概率；页面按 `observed_on` 时间逆序展示（后端仍按严重度选取最近 12 条，避免较早的 critical 提醒被挤出）。
- 默认证券优先级：URL `?security=` > 本浏览器 `localStorage` 的上次成功加载证券（`quantaxis.vpa.lastSecurity`）> 后端 `defaults.security_id`。只有 bars 成功加载后才写入，非法身份不保存，不写数据库。
- `analysis.outlook.horizon_forecasts`：5/10/20 日走样本外概率；每行显示模型、样本量、Brier 技能分与 t 值。
- 提交运行：`POST /vpa/api/analyze`（`kind=analyze` + `request_id` + `cursor_date`）；运行列表 `GET /vpa/api/runs`。
- K 线默认前复权（`mode=qfq`）；页面不把 raw 当作 qfq 的替代。
- 图谱主图固定 420px（`:height="420"` 表示主图高度）；开 VOL 后总高 530、再加 MACD 为 640，副图各 110px 向下追加，不挤占主图。与缠论图同一套高度模型。

## 页面结构与状态

- 证券名称：页面头部、图谱卡片、基础信息卡统一使用 `SecurityTag`（代码 + 名称，点击进入行情详情）。
- 级别切换：`日线 / 60分钟`；日线显示日 K 与日线事件/概率，60 分钟显示 60 分钟 K 与 bar 级事件，概率为空并标注“intraday_not_calibrated”，两套数据不混用。
- 手动分析：`分析当前日线/60分钟` 按钮对当前页面证券提交 `kind=analyze`、当前 `timeframe`；60 分钟禁用回放/回测。
- 证券基础信息卡：显示市场、数据源、最新原始行情与涨跌、前复权快照区间/截止日、覆盖状态与单位；60 分钟显示最新 bar 时间与“按交易日复权因子”；行业、上市日期、流通股本、PE/PB 当前未采集，明确显示“未采集”。
- 热门股票卡：展示持仓次数、查看次数、最近活动与最新收盘；点击切换当前研究证券。排序是导航启发式，不是选股推荐。
- 全市场扫描卡：日线/60 分钟切换；显示最近批次状态/进度/成功失败数，以及最多 12 只证券的方向、强度、提醒与收盘；点击切换证券。60 分钟扫描只覆盖已采集 60 分钟数据的证券。
- 原始行情与快照口径分开显示：`latest_raw.date` 可能晚于 `snapshot_coverage.end`，页面提示“更新快照后才能看到更近的 K 线”，不静默换源。
- 行情未加载时按钮禁用，并显示空态；加载失败显示后端 `error` 与重试。
- 回放是**本地逐根浏览**，不触发后端回放任务，也不代表未来收益。
- PIT 未核验时显示 warning 标签，不隐藏。
- 概率缺失或只有基准概率时显示“无有效优势/未伪造概率”，不把基准率包装成方向预测。
- 运行列表每 15 秒刷新；提交成功只表示受理，状态以后端为准。

## 验证

```bash
npm --prefix frontend test
npm --prefix frontend test -- vpa-view
npm --prefix frontend run build
```

`vpa-view` 交互测试覆盖：日线/60分钟切换、请求携带 `timeframe=60min`、K 线 `timeMode=datetime`、事件时间显示、扫描卡 60 分钟切换调用、当前股票 analyze 提交。

浏览器：`#/strategies/vpa` 加载默认证券，拖动回放游标，查看事件提醒、概率表、事件与特征；未启动 18089 时显示代理错误。

## 已知限制

- VAP 为日线 OHLCV 区间内均匀分配近似，不是逐笔价量分布。
- 周线仅由已完成日线聚合；没有日内 5/15/30 分钟多周期三角定位。
- 概率是走样本外的历史条件频率/正则化模型输出，样本少时区间很宽；不是样本外已部署模型，也不是收益承诺。
- 事件标记暂以表格与图表方向标记展示，未按事件类型绘制不同图标。
- 回放为客户端裁剪展示，不改写后端快照。
- 前复权图只读取单个 QFQ 快照；日增量采集写入的是单日快照，因此图表可能停在旧快照末日。页面如实提示原始行情日期与快照截止日，跨快照拼接需单独设计。
- 热门股票只统计 `environment=dev`、带 `security_id` 的持仓操作与查看记录；缺字段的历史操作不计入，排序不代表推荐。
- 基础信息卡的行业、上市日期、流通股本、PE/PB 尚无采集来源。
- 全市场扫描使用最近 420 个自然日（满足最少 120 根），不是全历史；扫描摘要不等于完整单股分析，也不构成交易信号。
- 60 分钟级别使用最近 60 个自然日（约 240 根），只输出事件/结构，不输出概率/回测；当前小时线数据需先通过 60 分钟采集任务写入，未采集的证券在扫描中显示不可用。
- 扫描批次可能持续较长时间；页面每 60 秒刷新一次，关闭页面不会取消后端任务。
