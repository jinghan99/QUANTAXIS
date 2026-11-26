# VPA 量价研究工作台

当前状态：**vpa_v2 已把原书的主要量价方法抽象为事件、结构、形态、VAP 近似、周线校验、事件提醒和走样本外涨跌概率；日历扩展到1990–2026并只存MongoDB，89项VPA测试及真实只读分析已通过。完整目标仍有未完成项**。最新进度见 [PROGRESS.md](PROGRESS.md)。构造数据回测不能代替真实资金回测，历史 PIT、样本外部署与生产准入尚未通过。

## 职责索引与完整链路

策略 ID `vpa`；量价参数 `vpa_v2`（`parameters_v1.json` 保留为历史快照）；交易策略 `vpa_daily_long_v1`。书籍来源、EPUB 哈希及章节映射见 [source_manifest.json](source_manifest.json)，不复制原书正文或图片。

| 职责 | 子包 README | 入口 |
| --- | --- | --- |
| 获取 | [QAFetch/vpa](../../QAFetch/vpa/README.md) | MongoVPAInputs；项目级 MongoTradingCalendar |
| 数据 | [QAData/vpa](../../QAData/vpa/README.md) | 市场输入契约、prepare_bars |
| 指标 | [QAIndicator/vpa](../../QAIndicator/vpa/README.md) | calculate_features、volume_at_price、higher_timeframe_context |
| 策略 | 本包 | VPAStrategy、frames、ResearchService、run_backtest |
| 成交 | [QAMarket/vpa](../../QAMarket/vpa/README.md) | validate_reference、opening_fill、Costs |
| 账户 | [QIFI/vpa](../../QIFI/vpa/README.md) | ResearchAccount |
| 保存 | [QASU/vpa](../../QASU/vpa/README.md) | ResearchRepository |
| 策略 web | [QAWebServer/vpa](../../QAWebServer/vpa/README.md) | vpa_routes、web/index.html、app.js、styles.css |

调用链：既有 MongoDB 行情/显式参考证据 → 获取与就绪检查 → 数据规范化/复权一致性 → 滞后指标/结构/VAP/周线 → 事件与条件情景 → 走样本外概率与提醒 → 回测账户/成交（仅资金回测）→ 研究结果保存和读回 → HTTP 页面。

股票池：单股图表/回测仍由用户明确指定；2026-11-08 起新增**每日全市场日线扫描**，只做研究摘要，不选股下单、不自动交易。无跨股评分或排序，扫描结果不是推荐。5/10/20 日概率来自本证券历史的走样本外条件频率/正则化模型，不是跨股模型，也不声称已部署或已校准。预期收益仍不作为可执行收益承诺。

`features.py` 仅兼容委托到 QAData/QAIndicator；策略 contracts 保留旧公共类型导出。原四个扁平测试已迁入对应职责目录。正常应用可用 QUANTAXIS.<职责>.vpa；独立入口以 components.py 装配同一批真实子包，避免父应用初始化无关账户/索引，不创建虚假父模块或替换既有应用模块。

## 本机启动与副作用

仓库根目录、既有 Windows quantaxis 环境：

```powershell
& 'C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe' run/start_backend.py --env dev --enable-collection
```

VPA 适配器由 `QUANTAXIS/QAWebServer/strategies/vpa.py` 的 `mount(database)` 在主后端 18089 内挂载，页面在统一前端 `#/strategies/vpa`；旧 18092 独立页面与 `run/start_vpa.py` 已移除。读取现有 `%LOCALAPPDATA%/quantaxis-local/database.json`；不复制凭据、不另建连接配置、不回退本地库。

挂载时会写入/核对四个 dev VPA 研究集合及索引（幂等），只读行情，不启动采集、调度或网关。

## 每日自动维护与全市场日线扫描（2026-11-08）

**连续前复权快照（canonical）**：`QUANTAXIS/QASU/qfq_canonical.py` 从已存 `stock_day` RAW 和 `stock_xdxr` 事件重建每只证券的连续 QFQ 序列，固定 `snapshot_id=dev-qfq-canonical`；每日采集成功后自动调用，按 `(snapshot_id, market, code, date)` upsert 并删除陈旧日期，写后核验日期集合、锚点因子、OHLC×因子、版本字段与元数据。RAW 读取上限默认 4000 根，取**最近** 4000 根后按日期升序。无新除权事件时只追加新日期（adj=1，沿用当前锚点与版本），有新事件或全量修复（`mode=full`）才整段重算；追加失败保留旧数据并标 failed。元数据集合 `stock_day_qfq_canonical`（`environment+security_id` 唯一索引）记录首尾日期、行数、算法、RAW/事件版本、内容哈希与状态。旧的按任务快照保留作审计，VPA 与行情 K 线优先读取 canonical，失败时回退旧逻辑并明确 `snapshot_kind`。

**定时任务**：`daily_schedule.latest_closed_day` 用项目交易日历取最新已收盘交易日（节假日/周末回退），日线增量任务不再把当天日期直接当结束日。开启 `QA_ENABLE_DAILY_COLLECTION_JOB=1` 后，16:10 日采集、20:00–23:59 每 30 分钟检查一次：只有在最近一次全市场日线增量任务终态且覆盖最新 bar 后，才运行全市场 VPA 扫描；同日完成/部分完成不重复运行，失败可下一次重试。

**扫描**：`QAStrategy/vpa/scanner.py` 使用最近 420 个自然日（仍满足最少 120 根）的 canonical QFQ 序列，对每只证券运行 `VPAStrategy.analyze`，把方向、阶段、证据强度、概率、提醒计数、最近事件和收盘写入 `vpa_daily_scans`（`environment+security_id+as_of_date` 唯一）；批次状态写 `vpa_daily_scan_runs`。结果只用于研究筛选，`production_eligible=false`。

```bash
# 一次性回填规范快照（只读 dry-run 去掉 --write）
/home/jinghan/.venvs/quantaxis/bin/python run/sync_canonical_qfq.py --all --write

# 手动/验收运行全市场日线扫描
/home/jinghan/.venvs/quantaxis/bin/python run/run_vpa_daily_scan.py --write --workers 2
```

```bash
curl -s http://127.0.0.1:18089/vpa/api/scans
curl -s 'http://127.0.0.1:18089/vpa/api/scans/latest?limit=20'
curl -s -X POST http://127.0.0.1:18089/vpa/api/scans -H 'Content-Type: application/json' -d '{}'
```

回填/扫描会写共享 dev 库；prod 仍不挂载 VPA 策略，定时任务仅在明确开启 flag 的进程注册。扫描不创建账户、不连接交易网关、不下单。

## 60 分钟级别（2026-11-09）

日线与 60 分钟是两个明确级别，不共用信号或快照：

- 数据：`stock_min.type='60min'`，每根 bar 有 `datetime`/`trade_date`；采集侧对分钟级统一声明 `volume='shares'`（TDX 60 分钟 vol 本身是股数，日线才是百股手）。价格按该交易日的 canonical 日线 QFQ 因子调整，`price_basis='daily_qfq_factor_applied'`；不再对分钟 bar 做第二次复权。
- 分析：`QAData/vpa/intraday.py` 校验 bar 结束时间（10:30/11:30/14:00/15:00）、OHLC、量额、成交均价与日线因子；`QAStrategy/vpa/intraday.py` 复用 bar 级特征、支点、结构和事件规则，事件时间为完整 datetime。60 分钟只输出事件/结构/提醒，**不输出日线概率、预测或回测**，`validation_status='intraday_not_calibrated'`。
- API：`POST /vpa/api/chart`、`POST /vpa/api/preflight`、`POST /vpa/api/analyze` 增加 `timeframe: day|60min`；60 分钟仅支持 `kind=analyze`、`mode=retrospective_reconstruction`，不支持 replay/backtest/PIT。
- 扫描：`GET /vpa/api/scans?timeframe=60min`、`/scans/latest?timeframe=60min`、`POST /vpa/api/scans {timeframe:'60min'}`；小时线摘要写 `vpa_intraday_scans`（`environment+security_id+as_of_date+bar_time` 唯一），不覆盖日线摘要。
- 页面：VPA 页“级别 日线/60分钟”切换；K 线按 datetime 渲染；“分析当前日线/60分钟”按钮对当前页面证券提交人工分析；扫描卡也有日线/60分钟切换。

2026-11-09 真实验证：
- 60 分钟采集任务 `4257d308...`：SH:600000/SH:601899/SZ:000001 各 172 根（2026-09-01–2026-11-06，4 根/日）。
- `POST /vpa/api/chart timeframe=60min`：SH:600000 返回 172 根、`snapshot_kind=intraday`、169 个 datetime 事件，`validation_status=intraday_not_calibrated`。
- 人工分析运行 `43f37bad...`：`status=partial`、172 根、169 事件、`timeframe=60min`；事件写入 `vpa_research_events`，`event_count=169`。
- 60 分钟扫描运行 `e40b7a58...`：3/3 成功、`vpa_intraday_scans` 写入 3 条、`bar_time=2026-11-06 15:00`。
- 当前全市场小时线数据尚未全量采集，因此小时线扫描只显示已采集的证券；日线扫描仍为 5579 只。小时线采集任务 lookback 已调整为 60 天（约 240 根），15:10 运行；15:00–23:59 每 30 分钟检查后触发小时线扫描。

2026-11-09 实际验收（Ubuntu quantaxis 环境）：
- 全市场规范快照回填：`5579/5579`（`succeeded=3762`，`skipped=1817`，`failed=0`），共 `7,985,439` 条 `dev-qfq-canonical` 行，4 线程耗时 `1240s`；随后再次同步 `5579` 全部 `skipped`，证明幂等；`stock_day_qfq_canonical` 完成状态 `5579`、失败 `0`。
- `SH:600000` 默认结束日由 `2026-10-30` 变为 `2026-11-06`，`/vpa/api/chart` 返回 `snapshot_kind=canonical`、1658 根、末根 `2026-11-06`；`SH:601899` 同样返回 11 月 K 线。
- 全市场日线扫描 `baf3ef49...`：`total=5579`，`succeeded=4579`（`completed=3908`、`partial=671`），`unavailable=1000`，`failed=0`，耗时 `8227s`；每只证券写入 `vpa_daily_scans`（`as_of_date=2026-11-06`），共 `5579` 条。不可用原因逐条保留：日历覆盖证据不足 483、量能口径不可比 399、少于 120 根 82、成交均价超出 OHLC 容差 35、非 A 股身份 1。
- `jobs_dev` 已注册 `stock_daily_incremental`（下一运行 2026-11-09 16:10）与 `vpa_daily_scan`（下一运行 2026-11-09 20:00），时区 Asia/Shanghai。
- 真实采集链路验证：任务 `d93f096b...`（SH:600000，2026-07-01–2026-11-06）写入 87 条任务 QFQ，采集回执中 `canonical.status=skipped`（序列未变）、`canonical_failed=0`；证明日采集会调用规范快照同步且幂等。追加路径由 `test_new_bar_extends_the_same_snapshot` 与 `test_appended_canonical_series_is_accepted_by_vpa_inputs` 覆盖，后者用追加后的 canonical 直接跑 `MongoVPAInputs.load`。
- 测试：后端合计 `170` 项通过（含 13 个 VPA 职责目录、canonical、scan repository、daily schedule、daily collection、strategy registry）；前端 `97` 项通过、`vue-tsc + Vite` 构建通过。

以下为 2026-11-02 的历史验收记录（当时仍使用独立 18092/18093 进程），保留原文，不代表当前入口：

## 输入、来源与时间

输入包含明确证券身份、完整有序交易日历、来源/版本/可得时间、RAW/QFQ OHLCV、金额及复权因子/算法/锚点。股与百股手显式转换；价格与金额 CNY；量额保持原始交易口径。只消费分析日及以前数据，不排序修正、不去重、不补日、不猜停牌或身份。

逐根校验存储 QFQ=RAW×声明因子；历史前缀可显式重新锚定，并保留原快照、锚点和真实抓取时间，不用 RAW 替代 QFQ、不回写行情。涉及送转等量可比性不能确认时停止依赖结论。

1990–2026 沪深日历、2021-11-15 起北交所日历已迁移到 MongoDB：`trading_calendar_days` 存每个交易日，`trading_calendar_snapshots` 存逐年来源、官方休市区间、校验和内容哈希；不再使用 JSON 日历文件。2020–2026 使用逐年核对的交易所休市公告，2020春节使用 2020-01-27 延长休市公告；1990–2019 由迁移自千股千策的 `trading_days`/AKShare 接口提供，标记为 AKShare-only，未安装官方逐年公告。刷新默认只校验，`--write` 才写 Mongo；不一致拒绝写入。每日08:35（Asia/Shanghai）的 `trading_calendar_daily` 增量任务只 upsert 最近45天并重建受影响年份元数据，不删除历史；AKShare不可用时保留上次校验通过的日历。北交所从 2021-11-15 开市日起支持；更早日期明确 unsupported，不套用沪深日历。其他未安装年份/市场 unsupported，不套用普通工作日。

历史重建模式使用实际捕获的数据重做研究，不能证明历史 PIT；严格 PIT 模式使用历史决策时钟验证来源时间，回放/回测还要求逐根历史 bar 版本。不能将事后抓取时间改成过去。默认最少120、最多2000根已完成日线。缺失、过时、未来证据、非法 OHLC、混源/单位或缺日期显式失败；单价 bar 形态缺失，不补概率或方向。

## 初始工程规则

这些数值全部是未优化、未市场验证的工程假设：

- 相对量 = 当前成交量 / **此前 20 根**成交量中位数。高量 ≥1.5、极高量 ≥2.5、低量 ≤0.7。
- 振幅为 `high-low`，实体为 `abs(close-open)`，两者分开。相对振幅和相对实体都除以此前 20 根振幅中位数；宽振幅 ≥1.5，低实体推进 ≤0.7。
- 实体、上下影线和收盘位置另按当根振幅归一化。长影线 ≥0.6，小实体 ≤0.3；长腿十字实体 ≤0.15、两边影线各 ≥0.3。方向确认要求实体比例 ≥0.5，收盘位置 ≥0.7 或 ≤0.3。
- ATR 是此前 14 根真实波幅的算术平均，包含相对前收的缺口；不是 Wilder 平滑，也不是已经可执行的止损。
- 支点采用书中的孤立支点定义：高点需中间 high 与 low 都高于左右各两根，低点需两者都低于左右；同价平台不任意取点。发生于 t 的支点最早在 t+2 收盘确认，结构从 t+3 才使用。单支点可形成 provisional 边界，标记来源，不伪装成多次触及区间。
- 最近 120 根内已确认支点形成区域；同类支点价差不超过 0.5 ATR、优先至少两次触及，区域两边各扩 0.5 ATR；ATR 均为当日以前的值。没有多触点区间时，最近单支点可作 provisional 边界；仍无边界时，才用日线 OHLCV 近似的 VAP 高量节点补位并明确标注。高低支点同时有效抬升/降低且变化超过 0.5 ATR，才标记结构上升/下降，否则为区间或未确定。数值误差不当作新趋势。
- 支撑和阻力依据前收位置选择；必须有两个分离的已知区域，此前 10 根振幅不超过 6 ATR，且近期均量不超过此前均量的 1.25 倍，才标记盘整（书中强调横盘缩量）。区间持续时间用于因果强度提示，不直接预测涨幅。
- 突破使用当前 bar **之前**已知区域、高量、收盘方向及收盘位置，先待确认；下一根及以后收盘保持越过边界才确认。跌回/升回区域另一侧失败。未放量却越过边界的 bar 记为 false_breakout，提示书中“伪突破”，不当作已确认突破。
- 潜在止跌/止涨或高潮事件要求此前趋势、区域、相对量和 K 线位置相互支持，先待确认。未来收盘超过事件高点/低点才确认，越过反向失效点则失败。
- 供给/需求测试只能出现在已确认的结构事件之后，缩量回测原区域后仍需后续收盘确认。同一母事件已有待确认测试时不重复创建。放量回到原区域形成 failed_supply_test / failed_demand_test，方向与母事件相反，提示测试失败。
- 待确认事件最多等待 5 根后续有效日线；第五根仍可确认，否则过期。确认后的事件仍可失效，完整保留确认日期和状态变化。
- 新增书中单根/多根语义：射击十字星、锤头线、吊人线、高/低量长腿十字、放量滞涨/承接、放量止涨/止跌序列、上涨/下跌量价背离、多根量价确认、伪突破、失败测试。重复上/下影线在同一价格区 2–3 次且放量时形成 selling/buying climax sequence。
- 单价 bar 的形态分数为缺失值，方向输出未确定；历史振幅/量基准无法计算时停止分析。不回填早期缺失特征。

事件时序为 `pending -> confirmed / failed / expired`，已确认事件可再 `failed`。量价相互确认本身是当下 `observed` 证据，与未来走势已确认分别表达。`observed_on` 永不挪到更早日期，后续确认另记 `confirmed_on` 及 `transitions`。

## 预测与提醒（vpa_v2）

`forecast.py` 对当前最近的方向性事件给出 5/10/20 日上涨/下跌概率和提醒。反过拟合规则在查看结果前固定：

- **预注册候选**：只有“同向事件频率”和“6特征L2逻辑回归”两个模型可参与选择；同类/同族/全部方向性事件仅作诊断展示，不参与选择，限制数据窥探。事件族本身按书中吸筹/派发/突破/测试预定义。
- **走样本外**：每个历史测试事件只用“其 horizon 在测试事件之前已经走完”的更早事件训练；当前概率只用决策日及以前已走完的样本。
- **收缩**：频率估计向扩张窗口的无条件基准率做经验贝叶斯收缩（默认强度 8），小样本不直接取 0%/100%。
- **正则化挑战者**：6 个预先写死的书中特征（事件方向、周线趋势、20日趋势、POC 位置、量能级别、方向×周线），L2 逻辑回归；不在同一数据上调超参数。
- **选择规则**：复杂度惩罚（base 0 / 同向 0.005 / 同族 0.01 / 同类 0.02 / 逻辑回归 0.03）；非基准模型必须同时满足最小样本 15、Brier 技能分 ≥1%、配对 t ≥1.64，否则回退基准率。
- **重叠样本修正**：5/10/20 日收益重叠，显著性用 Newey–West/HAC 标准误（滞后=horizon-1），不用朴素 t 检验。
- **期限不挑最优**：三个期限全部报告；headline 只取按 5→10→20 顺序第一个通过门槛的期限，不按最高技能分挑期限，避免又一次样本内选择。
- **输出证据**：每期限显示模型、估计样本、Brier、基准 Brier、技能分、HAC t 值、95% 区间；`predictive_status` 区分 `validated_out_of_sample` 与 `no_validated_edge_base_rate`，`evidence_grade` 再分 `strong`（t≥1.96）/`marginal`/`none`。
- **边界**：仍是无交易成本、以信号收盘为参考的统计研究；不是已部署模型、不是收益承诺。

事件提醒只汇总最近 10 根内的事件，按 critical/warning/info 排序，带触发价、失效价、方向、关联事件和（若可用）概率。

## 研究回测

交易规则冻结于 execution_policy_v1.json：新确认向上突破/供给测试形成入场，多空冲突阻止入场；收盘信号在下一交易日开盘尝试成交。原事件失败、反向确认或最长持有期形成下一日退出。单股、只做多、不加仓，预算/最大仓位明确给定。

资金/费用 Decimal 按分舍入，JSON/BSON 金额字符串。约束 T+1、资金、交易单位、ST、停牌、涨跌停、滑点与费用；开盘位于不利限价拒绝成交，不猜盘口队列。成交和估值采用原始 RAW。公司行为账户结算未实现，相关区间 unsupported。期末持仓按真实收盘估值，不虚构窗口外平仓。费率是显式研究假设，基准为不计息现金，不声称超越市场指数。

必须有逐日上市/ST/停牌/涨跌停/交易单位及来源可得时间证据。当前共享库缺少完整历史执行证据，真实资金回测被阻止，收益显示缺失。构造测试只验证状态与资金规则，不能代替真实回测。

## Web、任务与保存

策略子页面仅在 QAWebServer/vpa/web 下维护；Canvas 绘图，无 Vue 源码构建、npm 或图表 CDN。缺失显示 -，加载/空数据/失败/partial 分开。

/vpa/api/ 下提供 GET defaults/securities/runs，POST preflight/chart/analysis/analyze/replay/runs/references，GET runs/{id}、events、trades、export，POST runs/{id}/cancel。图表与预检只读；任务/执行证据提交会写研究记录。参数以实际 handlers.py 为准。`chart` 响应同时包含 `outlook.alerts`、`outlook.horizon_forecasts` 和 `outlook.probability`。`chart` 可带 `include_analysis:false` 先返回 bars/indicators，`analysis` 接口单独返回分析；服务端按 `security_id + timeframe + mode + snapshot_id + effective window + raw/qfq 内容哈希 + parameter_hash + code_version` 做进程内 LRU（16 条 / 30 分钟），数据修订、参数或代码变化自动失效，首条分析仍执行完整计算。普通查询15秒，图表2000根、执行证据2000行、请求体2MB、分页limit=1..500。一个计算线程、两个读取线程，不阻塞 IOLoop；提交不等于完成。request_id 幂等、唯一活动键防重，取消请求以终态回执为准；不自动重跑历史任务。

共享 quantaxis 中仅四个 dev 研究集合：vpa_research_runs（状态/版本/摘要）、vpa_research_events（environment/run_id/event_id）、vpa_research_trades（environment/run_id/seq）、vpa_reference_snapshots（参考来源/版本/哈希）。显式 initialize 才创建索引，行情只读；不宣称跨文档事务。

**保存缺陷已修复并通过真实验收**：来源原有content_hash归一化为source_content_hash，content_hash保留为归一化记录指纹。上游输入不变；相同内容幂等，读回字段或指纹不符则失败。旧失败运行83cc776f-b43f-4c8c-8b16-6f36adbef133及旧参考记录保留，不作历史迁移。新SH分析运行9165033d-83e5-452a-be75-3caa818de932为partial、59事件，SZ分析68244e3f-0f18-4ae6-a878-11c523cf333c为completed、45事件；两者实际Mongo摘要、事件及HTTP导出均读回核验。

## 验证命令与实际结果

在仓库根目录执行隔离 VPA 套件：

```powershell
@'
import pathlib,sys,sysconfig,unittest
root=pathlib.Path.cwd()
sys.path[:0]=[sysconfig.get_path('purelib'),str(root),str(root/'QUANTAXIS/QAStrategy')]
names=['.'.join(p.relative_to(root).with_suffix('').parts) for p in sorted((root/'tests').glob('*/vpa/test_*.py'))]
suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(n) for n in names)
result=unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(not result.wasSuccessful())
'@ | & 'C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe' -I -B -S -
node --check QUANTAXIS/QAWebServer/vpa/web/app.js
```

2026-11-05：VPA 89项全部通过、0跳过（新增书中形态、失败测试、伪突破、序列、VAP、周线、日历刷新、走样本外概率和提醒用例）。前端 Vitest 75项通过，`vue-tsc --noEmit` 与 `vite build` 通过。真实只读分析 SH:600000/SZ:000001 各1653根（2020-01-02–2026-10-30），覆盖完整；结果见本批终端原文。会初始化无关数据库/索引的全目录测试未运行，不宣称完整项目回归通过。

真实输入：日历扩展后 SH:600000/SZ:000001各1653根（2020-01-02–2026-10-30）且覆盖通过，结果partial/completed，均非历史PIT验证。长历史下所有期限均未通过走样本外门槛，回退基准率；此前仅2026样本的 SH 10日边际优势消失，说明那是小样本噪声，不能作为预测能力证据。真实HTTP验证任务幂等、完整回放、取消终态、导出与Mongo读回；严格PIT返回422/unavailable，资金回测因执行证据缺失返回unavailable且无metrics。Chrome保存运行b8c290fc-42a8-4e54-abdd-e56e73e8a47a显示读回已核验，Mongo确认59事件；198根→197根前一日回放、资金回测禁用均再次观察。原文与截图见本地samples/vpa/2026-11-02/，详见PROGRESS；运行证据保留本地，不随源码提交。

剩余验收：真实资金回测所需执行证据、历史PIT可得性、完整源响应留档、社区入口接入、18092旧进程更新与PyCharm场景。wheel打包需单独报告；未生产部署、未下单。

## 回退和提交

只处理本批vpa职责子包、对应测试和run/start_vpa.py，保留既有改动、行情、失败运行和研究证据。用户已授权本批dev提交；源码提交不包含数据库配置、日志、截图或其他策略改动，不push、不合并、不部署；最终提交以dev Git记录为准。回退时可针对本批源码提交审阅revert方案，须另获确认；不回退或删除数据库证据。

## 信号消息（signals.py）

`signals.py` 只读取 `vpa_daily_scans` 的已保存结果，把偏多/偏空判定和
`observed_on == 扫描数据日` 的方向性事件转成消息；不重跑扫描、不补造。
扫描数据日落后于最后交易日时，来源在投递回执中标记 `degraded`，消息按扫描
数据日标注。测试：`python -m unittest tests.QAStrategy.signals.test_service -v`
（假输入覆盖 VPA 降级与事件消息）。
