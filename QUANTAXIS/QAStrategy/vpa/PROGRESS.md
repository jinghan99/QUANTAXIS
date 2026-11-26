# VPA 实施进度

2026-11-05，Asia/Shanghai。本批按原书重新比对后升级为 `vpa_v2`：补齐孤立支点双条件、射击十字/锤头/吊人、放量滞涨与承接、多根量价确认/背离、伪突破、失败供给/需求测试、2–3根放量止涨/止跌序列、VAP 近似、周线校验、价格形态候选、事件提醒和 5/10/20 日走样本外涨跌概率。随后迁移千股千策日历刷新接口，把全部交易日（1990-12-19–2026-12-31）写入MongoDB并删除JSON日历格式；新增每日08:35增量刷新任务。**89项VPA测试与1653根长历史只读分析通过；完整目标仍未完成。** 本页保留历史批次，不把研究实现等同于收益有效或生产准入；不push、不合并、不部署。

## vpa_v2（2026-11-05）实际结果

| 项目 | 状态 | 证据 |
| --- | --- | --- |
| 原书规则补齐 | 已实现 | `rules.py`、`Forecast`、新事件与形态；对应测试通过 |
| VAP（第9章） | 显式近似 | 日线 OHLCV 区间内均匀分配；不是逐笔成交价量分布 |
| 多周期（第11章） | 部分实现 | 已完成周线趋势/相对量；无日内 5/15/30 分钟三角定位 |
| 事件提醒 | 已实现 | `outlook.alerts`，含 critical/warning/info、触发/失效、概率 |
| 后续涨跌概率 | 走样本外 | 扩张窗口 + 经验贝叶斯收缩 + 6特征L2逻辑回归挑战者 + 复杂度惩罚 + 基准回退 |
| 过拟合控制 | 已实现 | 最小OOS样本15、Brier技能≥1%、配对t≥1.64；不达标回退基准率 |
| VPA测试 | 89项通过 | `Ran 89 tests ... OK` |
| 前端测试 | 75项通过 | Vitest 16个文件 |
| 日历扩展 | 通过 | 2020–2026官方休市快照；2020春节延长；逐年与迁移交易日表一致 |
| 真实只读分析 | 通过 | SH/SZ 各1653根（2020-01-02–2026-10-30）；长历史下所有期限未过OOS门槛，回退基准 |
| 前端类型构建 | 通过 | `vue-tsc --noEmit` 与 `vite build` 均通过；VpaView 已打包 |
| 真实资金回测 | 仍阻塞 | 缺逐日上市/ST/停牌/涨跌停/交易单位证据 |
| 历史PIT/生产/实盘 | 未执行 | 非本批授权 |

### 反过拟合口径

- 候选桶在看结果前固定：只有“同向事件频率”和“6特征L2逻辑回归”可选择；同类/同族/全部方向性事件只作诊断，降低数据窥探。
- 每个测试事件的训练集只包含 horizon 已在其之前走完的更早事件；当前概率只使用决策日及以前已走完的样本。
- 频率估计向扩张窗口基准率收缩（强度8），不把小样本直接当作0/100%。
- 逻辑回归只使用6个书中特征，L2=10，不在同一数据上调参。
- 复杂度惩罚 + 最小OOS样本/技能/t值；不显著则输出基准率并明确标注 `no_validated_edge_base_rate`。重叠horizon使用HAC标准误，`evidence_grade` 再分 strong/marginal/none。
- 每期限输出 Brier、基准 Brier、技能分、HAC t值、样本量，前端概率表可见；headline 按5→10→20取第一个通过门槛的期限，不按最高分挑期限；不做“稳赚/必涨”表述。

### 日历刷新（2020–2026）

- 项目级迁移 `QAFetch/trading_calendar_refresh.py`：支持 AKShare `tool_trade_date_hist_sina()`，也支持从千股千策 `trading_days` SQLite 离线读取；VPA 只读复用。
- 日历只写 MongoDB：`trading_calendar_days`（1990-12-19 至 2026-12-31 共8797个交易日 × SH/SZ；2021-11-15 起北交所1246个交易日）、`trading_calendar_snapshots`（逐年来源/校验/哈希）。不再生成JSON。写入前用官方休市区间与交易日表逐年核对，全部 matched。
- 2020 春节采用 2020-01-27 延长休市公告（1/24–2/2休市，2/3开市），避免把1/31–2/2误当交易日。
- 刷新默认只校验；`--write` 才写Mongo。分析路径只读Mongo，不再读JSON。
- 每日增量任务 `trading_calendar_daily` 在工作日08:35 Asia/Shanghai 执行：AKShare全量日期→仅upsert最近45天→重建受影响年份元数据；不删除历史。AKShare不可用时返回unavailable，保留上次校验通过的Mongo日历。
- 2026-11-05 已安装 `akshare 1.20.34`（Windows quantaxis 环境），真实调用 `tool_trade_date_hist_sina()` 返回8797个交易日（1990-12-19–2026-12-31）；每日任务真实执行 incremental，34条upsert、读回8797、source_kind=`akshare_tool_trade_date_hist_sina`。
- 长历史回测结果：此前仅2026样本的 SH 10日边际优势在1653根样本中消失，所有期限回退基准率；这验证了反过拟合门槛的必要性，不能把短样本优势当预测能力。

### v2 未完成/未验证

- [ ] 逐笔/分价成交量、主动买卖差（第12章差量）仍不可得。
- [ ] 更长历史（2019及以前）需要继续安装官方日历；当前只更新到2020–2026。
- [ ] 日内多周期三角定位未实现；只有周线聚合。
- [ ] 概率仍是单证券历史研究，未做跨股池化、交易成本后收益或样本外部署。
- [ ] 真实资金回测、历史PIT、生产准入未完成。

## 2026-11-02 历史批次

## 阶段状态

| 阶段 | 状态 | 证据/限制 |
| --- | --- | --- |
| 原书规则/初始核心 | 已实现，原46项本轮通过 | 无市场有效性或概率校准结论 |
| 职责包/兼容入口 | 已实现 | 八职责按vpa组织，原四个测试迁移，源码启动验证 |
| 行情/官方日历 | 真实读取通过 | 两只证券各198根、明确快照、日历覆盖通过；行情只读 |
| 指标页/单步回放 | Chrome再次通过 | 198根→197根，游标2026-10-29 |
| 账户/成交模型 | 构造契约测试通过 | Decimal/T+1/费用/限价及信号次日成交通过；不作为市场收益证据 |
| 真实分析保存 | 修复后通过 | SH59事件、SZ45事件，摘要/事件/导出读回与幂等通过；旧失败记录保留 |
| 完整回放/取消 | 真实HTTP通过 | replay完成；独立取消任务到cancelled，活动键释放 |
| 真实资金回测 | 阻塞 | 缺逐日上市/ST/停牌/涨跌停/交易单位证据，收益保持缺失 |
| 来源原始响应 | 未完成 | 有公告摘录/链接/版本，未归档完整HTTP响应 |
| 社区8080入口 | 未接入 | 仅独立18092页面可用 |
| Git业务提交 | 本批dev交付 | 八职责vpa包、对应测试、独立入口及MD；不混入配置/其他策略/运行证据 |
| wheel打包 | 未支持 | setup.py显式PACKAGES未登记vpa；只声明源码目录启动 |
| 生产/模拟/实盘 | 未执行 | 非本批授权 |

## 原文证据

位置：本地 samples/vpa/2026-11-02/，不包含凭据。

| 文件 | 实际结果 |
| --- | --- |
| unit-tests.log | 修复前Ran 68 tests; FAILED (failures=1, errors=4)，63通过；保留 |
| unit-tests-fixes-01.log | 修复后Ran 72 tests; OK；0失败/错误/跳过 |
| launcher-regression.log、launcher-regression-fixes-01.log | 修复前后均Ran 16 tests; OK；本地既有启动器回归文件不随本批提交 |
| fixture-diagnosis.log | PyMongo有__next__、夹具无；原样本1支点/0交易，内存非平台样本28支点/买卖各1笔 |
| real-input-readonly.log | SH:600000 partial/59事件，SZ:000001 completed/45事件；各198根，coverage_verified=true，写库0 |
| persistence-diagnosis.log | failed终态与源文件哈希/记录哈希冲突原文 |
| chrome-verification.json | 浏览器观察、运行ID、保存失败与资金回测禁用 |
| overview.png、backtest-gate.png | 真实图表与阻塞截图 |
| server-stdout.log、server-stderr.log、server-process.json | 独立服务输出、失败堆栈及启动进程记录 |
| http-mongo-fixes-01.json、http-mongo-fixes-01.log | 真实HTTP原始响应及Mongo摘要/事件读回；保存、幂等、回放、取消、导出、PIT与回测门槛通过 |
| chrome-fixes-01.json、chrome-run-readback-fixes-01.json | 页面成功回执、回放/禁用状态，以及浏览器保存任务的Mongo记录 |
| save-readback-success-fixes-01.png | 页面显示“保存读回已核验”及对应运行ID |
| static-and-chrome-readback-fixes-01.log | 45个Python AST、4个JSON及浏览器任务真实读回通过 |
| server-temp-18093-fixes-01.log | 临时服务启动与240秒自动退出原文；exit_code=0 |

静态检查通过：45个Python文件AST、4个JSON、node --check。完整项目回归未运行，部分既有测试会初始化无关数据库/索引，不在本批授权内；不用局部通过证明全部通过。日志、截图、HTTP响应保留本地，不随源码提交；本页保留可追踪的状态、运行ID及证据位置。

## 已确认并完成的三处修复

1. tests/QAFetch/vpa/test_inputs.py：夹具Cursor补齐__iter__/__next__/StopIteration，不改正式读取或数据源；6项获取侧测试通过。
2. tests/QAStrategy/vpa/test_backtest.py：等高平台样本改为slope=0.002、有明确支点的构造样本，不放宽生产严格支点规则；4项回测测试通过，不能称为市场收益。
3. QUANTAXIS/QASU/vpa/repository.py：来源哈希归一化为source_content_hash，记录content_hash按归一化payload计算，读回同时验证字段及记录指纹。新增4项回归覆盖实际日历输入、重复/规范化输入幂等、来源冲突及缺失/异常读回；保存侧6项通过。旧失败记录与旧参考均未修改。

用户明确回复“确认修复这三处”后执行；随后另行确认临时18093验收。默认18092配置、正式行情、交易规则和其他服务均未修改。

## 真实HTTP与Mongo读回

数据快照63a962c4b4964d0ab0a7247af183df88，日期2026-01-05至2026-10-30。模式retrospective_reconstruction，非历史PIT。

| 运行ID | 业务终态与核验 |
| --- | --- |
| 9165033d-83e5-452a-be75-3caa818de932 | SH:600000 analyze，partial，59事件；缺结构区间的partial不改成completed |
| 68244e3f-0f18-4ae6-a878-11c523cf333c | SZ:000001 analyze，completed，45事件 |
| 60beb362-2e23-4a36-9152-a73362c20338 | SH:600000 replay，completed，59事件 |
| c11fa688-4c5c-4da4-9fb0-59f554ec1658 | replay取消请求，cancelled，0事件 |
| 250566a8-189a-4465-b305-56c599b9bf9c | backtest，unavailable，0事件、无metrics；未制造执行证据或收益 |
| b8c290fc-42a8-4e54-abdd-e56e73e8a47a | Chrome保存SH分析，partial，59事件，readback_verified=true |
| 83cc776f-b43f-4c8c-8b16-6f36adbef133 | 旧failed终态及reference write/readback mismatch原文保留 |

前五项经真实HTTP提交/查询，Mongo独立读取摘要与事件并验证result_hash、事件数、HTTP导出及活动键释放；成功分析/回放重复request_id返回同run_id。新日历参考source_content_hash保留原资源哈希，content_hash可从存储记录重算；旧记录保留。严格PIT回放预检返回HTTP422/unavailable。Chrome任务另行Mongo核验，不以页面成功文字代替持久化证据。

## 后续验收

- [x] 三处窄修复确认、完成与复测。
- [x] 真实分析、事件及摘要保存读回成功。
- [x] 真实回放、取消、幂等、导出及Chrome复验。
- [ ] 取得可追溯执行证据并完成真实资金回测；缺失时保持不可用。
- [ ] 历史PIT可得性独立验证，不回写抓取时间。
- [ ] 参考来源完整响应归档及版本校验。
- [ ] 社区入口接入与浏览器验收。
- [ ] 18092旧进程更新及PyCharm场景验收。
- [ ] wheel打包单独报告与确认，不顺手修改setup.py。

源码交付的staged范围、UTF-8与diff按本次提交核对；提交结果以dev Git为准。以上未完成事项保留后续批次，不把研究代码交付等同于完整目标完成。

## 服务状态

18092旧进程初始PID=38796；本批自动审批拒绝其重启命令（返回理由仅为blocked by policy），命令未执行。用户暂时无法手动重启，另行确认使用临时18093进程。临时进程沿用run/start_vpa.py的serve配置装配、不调用initialize，240秒到期后server/service/client清理，进程exit_code=0；不把临时验收当作18092已更新。

既有18089/8080/18091未由本批重启；正式行情未写入，未注册调度、未连接交易网关。只在quantaxis既有四个dev研究集合保存授权的研究运行、事件与参考，旧证据保留；连接配置/凭据不纳入提交。后续运行状态需实时核验，不能凭本文件判断服务存活。
