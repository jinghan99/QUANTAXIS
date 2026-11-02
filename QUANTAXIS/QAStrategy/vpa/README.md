# VPA 量价研究工作台

当前状态：**跨模块研究实现、72项VPA测试及真实分析保存读回已通过，本批源码在dev交付；完整目标仍有未完成项**。最新进度与原文见 [PROGRESS.md](PROGRESS.md)。构造数据回测不能代替真实资金回测，历史 PIT 与生产准入尚未通过。

## 职责索引与完整链路

策略 ID `vpa`；量价参数 `vpa_v1`；交易策略 `vpa_daily_long_v1`。书籍来源、EPUB 哈希及章节映射见 [source_manifest.json](source_manifest.json)，不复制原书正文或图片。

| 职责 | 子包 README | 入口 |
| --- | --- | --- |
| 获取 | [QAFetch/vpa](../../QAFetch/vpa/README.md) | MongoVPAInputs、calendar_window |
| 数据 | [QAData/vpa](../../QAData/vpa/README.md) | 市场输入契约、prepare_bars |
| 指标 | [QAIndicator/vpa](../../QAIndicator/vpa/README.md) | calculate_features |
| 策略 | 本包 | VPAStrategy、frames、ResearchService、run_backtest |
| 成交 | [QAMarket/vpa](../../QAMarket/vpa/README.md) | validate_reference、opening_fill、Costs |
| 账户 | [QIFI/vpa](../../QIFI/vpa/README.md) | ResearchAccount |
| 保存 | [QASU/vpa](../../QASU/vpa/README.md) | ResearchRepository |
| 策略 web | [QAWebServer/vpa](../../QAWebServer/vpa/README.md) | vpa_routes、web/index.html、app.js、styles.css |

调用链：既有 MongoDB 行情/显式参考证据 → 获取与就绪检查 → 数据规范化/复权一致性 → 滞后指标 → 事件与条件情景 → 回测账户/成交（仅资金回测）→ 研究结果保存和读回 → HTTP 页面。

股票池是一只用户明确指定的证券，不全市场扫描、不自动采集。无跨股评分或排序，无模型、训练或概率校准。5/10/20 交易日只是待研究评价窗口，概率、预期收益和分期限预测保持缺失。

`features.py` 仅兼容委托到 QAData/QAIndicator；策略 contracts 保留旧公共类型导出。原四个扁平测试已迁入对应职责目录。正常应用可用 QUANTAXIS.<职责>.vpa；独立入口以 components.py 装配同一批真实子包，避免父应用初始化无关账户/索引，不创建虚假父模块或替换既有应用模块。

## 本机启动与副作用

仓库根目录、既有 Windows quantaxis 环境：

```powershell
& 'C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe' -B -X utf8 run/start_vpa.py --port 18092
```

读取现有 `%LOCALAPPDATA%/quantaxis-local/database.json`；支持 `--database-config` / `QA_DATABASE_CONFIG` 指向同一权威配置。不复制凭据、不另建连接配置、不回退本地库。

首次初始化需显式加 `--initialize`；它会写入/核对四个 dev VPA 研究集合及索引，必须有对应授权。本批已确认并于 2026-11-02 执行。启动绑定本机端口并建立连接和线程池，不启动采集、调度或网关。

页面：`http://127.0.0.1:18092/strategies/vpa`。本批未重启原 18089/8080/18091 服务，尚未接入社区 8080 导航；PyCharm 调试器与生产部署未验收。

修复后的真实HTTP验收使用用户另行确认的临时18093进程，沿用本入口的serve装配，240秒后自动退出，不创建索引。18092旧进程未重启，不能把临时验收当作18092已更新；后续使用修复版须先由用户完成旧进程重启。本批仅验证源码目录启动；setup.py的显式PACKAGES尚未登记VPA子包，不声明wheel安装可用。

## 输入、来源与时间

输入包含明确证券身份、完整有序交易日历、来源/版本/可得时间、RAW/QFQ OHLCV、金额及复权因子/算法/锚点。股与百股手显式转换；价格与金额 CNY；量额保持原始交易口径。只消费分析日及以前数据，不排序修正、不去重、不补日、不猜停牌或身份。

逐根校验存储 QFQ=RAW×声明因子；历史前缀可显式重新锚定，并保留原快照、锚点和真实抓取时间，不用 RAW 替代 QFQ、不回写行情。涉及送转等量可比性不能确认时停止依赖结论。

2026 沪深日历来自已核对的[交易所公告](https://investor.szse.cn/disclosure/notice/general/t20251222_618087.html)，包括旧项目日历误列的 02-23、05-04、05-05 休市。其他年份/北交所日历未安装时 unsupported，不套用普通工作日。当前保存公告摘录/链接/版本/资源哈希，完整 HTTP 原始响应归档未完成。

历史重建模式使用实际捕获的数据重做研究，不能证明历史 PIT；严格 PIT 模式使用历史决策时钟验证来源时间，回放/回测还要求逐根历史 bar 版本。不能将事后抓取时间改成过去。默认最少120、最多2000根已完成日线。缺失、过时、未来证据、非法 OHLC、混源/单位或缺日期显式失败；单价 bar 形态缺失，不补概率或方向。

## 初始工程规则

这些数值全部是未优化、未市场验证的工程假设：

- 相对量 = 当前成交量 / **此前 20 根**成交量中位数。高量 ≥1.5、极高量 ≥2.5、低量 ≤0.7。
- 振幅为 `high-low`，实体为 `abs(close-open)`，两者分开。相对振幅和相对实体都除以此前 20 根振幅中位数；宽振幅 ≥1.5，低实体推进 ≤0.7。
- 实体、上下影线和收盘位置另按当根振幅归一化。长影线 ≥0.6，小实体 ≤0.3；长腿十字实体 ≤0.15、两边影线各 ≥0.3。方向确认要求实体比例 ≥0.5，收盘位置 ≥0.7 或 ≤0.3。
- ATR 是此前 14 根真实波幅的算术平均，包含相对前收的缺口；不是 Wilder 平滑，也不是已经可执行的止损。
- 支点须严格高/低于左右各两根。同价平台不任意取点；发生于 t 的支点最早在 t+2 收盘确认，结构从 t+3 才使用。
- 最近 60 根内已确认支点形成区域。同类支点价差不超过 0.5 ATR、至少两次触及，区域两边各扩 0.5 ATR；ATR 均为当日以前的值。高低支点同时有效抬升/降低且变化超过 0.5 ATR，才标记结构上升/下降，否则为区间或未确定。数值误差不当作新趋势。
- 支撑和阻力依据前收位置选择；必须有两个分离的已知区域，且此前 10 根振幅不超过 6 ATR，才标记盘整。
- 突破使用当前 bar **之前**已知区域、高量、收盘方向及收盘位置，先待确认；下一根及以后收盘保持越过边界才确认。跌回/升回区域另一侧失败。
- 潜在止跌/止涨或高潮事件要求此前趋势、区域、相对量和 K 线位置相互支持，先待确认。未来收盘超过事件高点/低点才确认，越过反向失效点则失败。
- 供给/需求测试只能出现在已确认的结构事件之后，缩量回测原区域后仍需后续收盘确认。同一母事件已有待确认测试时不重复创建。
- 待确认事件最多等待 5 根后续有效日线；第五根仍可确认，否则过期。确认后的事件仍可失效，完整保留确认日期和状态变化。
- 单价 bar 的形态分数为缺失值，方向输出未确定；历史振幅/量基准无法计算时停止分析。不回填早期缺失特征。

事件时序为 `pending -> confirmed / failed / expired`，已确认事件可再 `failed`。量价相互确认本身是当下 `observed` 证据，与未来走势已确认分别表达。`observed_on` 永不挪到更早日期，后续确认另记 `confirmed_on` 及 `transitions`。

## 研究回测

交易规则冻结于 execution_policy_v1.json：新确认向上突破/供给测试形成入场，多空冲突阻止入场；收盘信号在下一交易日开盘尝试成交。原事件失败、反向确认或最长持有期形成下一日退出。单股、只做多、不加仓，预算/最大仓位明确给定。

资金/费用 Decimal 按分舍入，JSON/BSON 金额字符串。约束 T+1、资金、交易单位、ST、停牌、涨跌停、滑点与费用；开盘位于不利限价拒绝成交，不猜盘口队列。成交和估值采用原始 RAW。公司行为账户结算未实现，相关区间 unsupported。期末持仓按真实收盘估值，不虚构窗口外平仓。费率是显式研究假设，基准为不计息现金，不声称超越市场指数。

必须有逐日上市/ST/停牌/涨跌停/交易单位及来源可得时间证据。当前共享库缺少完整历史执行证据，真实资金回测被阻止，收益显示缺失。构造测试只验证状态与资金规则，不能代替真实回测。

## Web、任务与保存

策略子页面仅在 QAWebServer/vpa/web 下维护；Canvas 绘图，无 Vue 源码构建、npm 或图表 CDN。缺失显示 -，加载/空数据/失败/partial 分开。

/vpa/api/ 下提供 GET defaults/securities/runs，POST preflight/chart/analyze/replay/runs/references，GET runs/{id}、events、trades、export，POST runs/{id}/cancel。图表与预检只读；任务/执行证据提交会写研究记录。参数以实际 handlers.py 为准。普通查询15秒，图表2000根、执行证据2000行、请求体2MB、分页limit=1..500。一个计算线程、两个读取线程，不阻塞 IOLoop；提交不等于完成。request_id 幂等、唯一活动键防重，取消请求以终态回执为准；不自动重跑历史任务。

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

2026-11-02：三处已确认修复后，VPA 72项全部通过、0跳过；启动器16项通过。45个Python文件AST、4个JSON和JS静态检查通过。会初始化无关数据库/索引的全目录测试未运行，不宣称完整项目回归通过。启动器回归使用本地既有tests/test_run_launchers.py，本批不提交该无关测试文件。

真实输入：SH:600000/SZ:000001各198根且覆盖通过，结果partial/completed，均非历史PIT验证。真实HTTP验证任务幂等、完整回放、取消终态、导出与Mongo读回；严格PIT返回422/unavailable，资金回测因执行证据缺失返回unavailable且无metrics。Chrome保存运行b8c290fc-42a8-4e54-abdd-e56e73e8a47a显示读回已核验，Mongo确认59事件；198根→197根前一日回放、资金回测禁用均再次观察。原文与截图见本地samples/vpa/2026-11-02/，详见PROGRESS；运行证据保留本地，不随源码提交。

剩余验收：真实资金回测所需执行证据、历史PIT可得性、完整源响应留档、社区入口接入、18092旧进程更新与PyCharm场景。wheel打包需单独报告；未生产部署、未下单。

## 回退和提交

只处理本批vpa职责子包、对应测试和run/start_vpa.py，保留既有改动、行情、失败运行和研究证据。用户已授权本批dev提交；源码提交不包含数据库配置、日志、截图或其他策略改动，不push、不合并、不部署；最终提交以dev Git记录为准。回退时可针对本批源码提交审阅revert方案，须另获确认；不回退或删除数据库证据。
