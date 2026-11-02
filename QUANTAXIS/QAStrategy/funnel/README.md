# 漏斗扫描策略：执行与验证

## 目标与阶段

将千股千策四层漏斗适配为 QUANTAXIS 开发环境的研究型选股。计算核心、模型组件、真实数据扫描、回测和交易准入分别验证。当前完整输入加载尚未完成，不能把模型概率或预检页称为完整选股结果。

## 跨模块组件索引

| 职责 | 子包与说明 | 入口 |
| --- | --- | --- |
| 输入与模型读取、就绪 | [QAFetch/funnel](../../QAFetch/funnel/README.md) | `MongoFunnelInputs`、`ModelArtifactSource` |
| RAW/QFQ 规范化 | [QAData/funnel](../../QAData/funnel/README.md) | `canonical_qfq_window` |
| 指标与五特征 | [QAIndicator/funnel](../../QAIndicator/funnel/README.md) | `indicators`、`features.feature_frame` |
| 策略规则与编排 | 本包 | `FunnelScanner`、`FrozenXgbModel`、`FunnelTaskManager` |
| 研究记录保存 | [QASU/funnel](../../QASU/funnel/README.md) | `ScanRepository` |
| HTTP 与页面 | [QAWebServer/funnel](../../QAWebServer/funnel/README.md) | `funnel_routes` |

正式应用内使用 `QUANTAXIS.<模块>.funnel` 路径。独立 dev 入口通过 [明确包装配](../../../run/_funnel_packages.py) 加载上述真实子包并注入依赖，避免同名包覆盖及父包隐式初始化；不创建伪造的 QUANTAXIS 父模块。

## 执行逻辑

1. 明确 run_id、dev/research、股票池版本、行情截止日、带时区决策时间和 Decimal 研究预算。
2. 获取侧预检存储、数据/工件、日期、版本和缺口；不在策略任务函数中实现模型文件或数据源就绪检查。
3. 策略接收显式输入：RAW 可交易状态、锚定截止日的 QFQ、交易日历、PIT 板块/财务、版本绑定的真实模型结果和特殊策略适用性。
4. 验证证券身份、日期集合、可得时间、单位、OHLC、复权锚点与模型时间边界。缺项返回 unavailable/unsupported，不补业务默认分。
5. 计算宏观、板块、基本面、趋势/回归双轨技术评分；结合风险权重、画像、流动性、概率融合、特殊策略、层门槛、相关性和容量限制生成 buy/watch/skip 及逐层原因。
6. 保存层保存研究运行和候选并读回；接口层映射状态、显示进度与原因。取消后未完成结果不准入。

参数来自 `parameters_v1.json`，来源版本为 `funnel_params_dual_momentum_flow_v3`；文件保存源原始配置、缺项域、代码默认解析后的完整参数及哈希。来源和差异见 [source_manifest.json](source_manifest.json)。默认规则参数不代表可填充缺失市场输入。

## 模型语义

工件版本 `xgb_20260901_2128_8c27a955`，读取和校验由获取侧负责。五特征采用源 compute_all_factors 公式及一根已观察 bar 的移位，不采用同名轻量函数的简化 ADX/20 日量比。推理遵循 early stopping 的 best_iteration 范围。

源标签期限为十交易 bar，概率不是明日收益概率。校准是明确保存的源默认 Platt 变换，未经过本批经验校准或样本外准入验证。工件时间元信息只有可证明的训练结束上界与可得日期，精确训练/验证切分日期未持久化；据此保守验证并保持 research_only。

## 时间、价格与副作用

特征仅使用决策时可得的完整 bar；财报可得时间与报告期分离；不以当前成员代替历史成员。技术输入为 QFQ，可交易价格/预算约束为 RAW。复权买入/止损/目标规划不可直接成交。

本包不连接数据库、不采集、不训练、不初始化账户、不下单。任务编排调用注入的读取/保存能力会产生已声明的研究记录；构造线程池和关闭管理器也有生命周期成本。生产交易准入始终为 false。

## 验证逻辑与命令

在仓库根目录使用 Windows quantaxis Python 3.11：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest discover -s tests/QAStrategy/funnel -t . -p "test_*.py"
```

覆盖正常、异常、空输入、重复身份、错误单位、未来/过期证据、缺因子、取消、预算、涨跌停、相关性、确定性、工件哈希和真实原生推理。源公式对照仅静态抽取纯函数，不导入源业务应用。构造数据只证明契约，不能证明真实行情覆盖或策略收益。

单证券真实验证须从 MongoDB 的完成回执选取完整 RAW/QFQ 窗口，核对内容/窗口版本和单位后输出特征日期、工件哈希及原始概率；这仍不证明交易日历或全市场/完整漏斗可用。完整扫描验收还必须具备全部真实输入、候选/淘汰证据和持久化读回。

## 验证状态

- 目录调整前：32 项核心/HTTP/任务测试与 16 项启动回归通过；历史浏览器运行 `c05ec514f1d742149d38d511fbfcc9f0` 因输入不足处于 unavailable。
- 本次迁移后：48 项漏斗测试及 16 项启动回归通过（合计 64）；取消保存路径的终态遗漏已按确认补齐。
- 真实只读输入：SH:600000，2020-01-02 至 2026-10-30 共 1,653 根，RAW/QFQ 内容及窗口哈希、锚点和声明单位校验通过；特征日期 2026-10-29。
- 原生推理与源 XGBClassifier 的 early stopping 范围对照通过；原始概率 0.5034751296043396，源默认变换后 0.479356，仅为十 bar 标签的研究组件输出。
- 18091 已重启并经真实 Chrome 点击扫描；运行 50b0845011d440359b43385cefb2e2c3 因覆盖统计 COLLSCAN/15 秒超时失败，候选记录 0，活动键已释放。原失败展示问题已在 2026-11-02 收尾批次修复；旧运行及超时原文继续保留。
- 原采集任务读回为 failed（1852/5225，11 项失败），本批未重跑或修改行情；计数为当前验证时点，不能作为实时数据。
- 完整上游套件的应用导入有索引副作用，本批未运行；PyCharm/WSL/生产均未验收。原文错误、哈希及前轮记录保存在 source_manifest.json。
- 未完成：完整四层 MongoDB 输入加载、板块/财务/日历及特殊因子适配、完整真实评分扫描、样本外/回测/交易准入。

## 2026-11-02 收尾验证

- 获取侧预检保留 15 秒查询超时，移除当前无业务意义的全市场 RAW/QFQ 覆盖聚合。完整输入 load 尚未实现，四项覆盖统计返回 JSON null，并显示未测得原因；集合存储条数不能代替覆盖完整性。
- 页面把 failed/cancelled/unavailable/unsupported 与 completed/partial 分开；未完成运行的候选数显示 `-`，已有中间记录仅供排查。正常完成且确实没有通过候选时显示 0；partial 单独提示部分完成。
- 本工作区 56 项漏斗测试与 16 项既有启动回归通过（72 项合计）。页面状态函数在已有 Node 中执行正常、部分、失败、取消、缺输入及未知状态契约，无新增 Node 依赖。
- 实际 Chrome 点击运行 `f2e3f3cd36bf4ee0aa11800900ee4ea5`：行情截至 2026-10-30、观察日期 2026-11-02、研究预算 100000 元；终态 unavailable/blocked、候选文档 0、business_success=false、活动键已释放。预检 HTTP 一次实测 0.0397 秒，模型工件组件 available。该耗时不是性能上限承诺。
- 历史失败运行 50b08450 的页面已核验：保留原始错误，候选数 `-`，显示未产生有效结论。取消展示由构造契约测试覆盖，本批未创建真实取消运行。
- 本批仅重启独立 18091 并保存研究运行，未启停 18089、重跑采集、修改行情、下单或部署。
- QAUtil 原有 2026 日历误含 02-23、05-04、05-05 三个休市日，已按[上交所公告](https://www.sse.com.cn/disclosure/announcement/general/c/c_20251222_10802507.shtml)只读登记；此批未改日历。板块、指数、财务及日历/状态等完整适配与全市场评分仍未完成。

### 当前代码的漏斗测试命令

在仓库根目录使用 Windows quantaxis 环境。以下只加载漏斗测试，不导入上游应用初始化；临时测试数据不证明真实业务成功。源项目纯函数对照在相邻 `thousand-stock-strategies` 存在时执行，否则明确 skip。真实模型工件及 XGBoost 3.2.0 为必需依赖；页面状态函数使用已有 Node，未安装时明确 skip。

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -B -m unittest tests.QAStrategy.funnel.test_contract tests.QAStrategy.funnel.test_parameters tests.QAStrategy.funnel.test_scoring tests.QAStrategy.funnel.test_model tests.QAFetch.funnel.test_model_source tests.QAFetch.funnel.test_inputs tests.QAData.funnel.test_normalize tests.QAIndicator.funnel.test_features tests.QASU.funnel.test_repository tests.QAWebServer.funnel.test_api
```

实际验证使用 `-I -S -B`，显式添加 quantaxis/site-packages 和仓库根目录后通过 unittest.loadTestsFromNames 加载同一组模块。工作区另验证 `tests.test_run_launchers` 共 16 项；该测试及其他 backend/frontend 启动脚本属于既有未提交工作，不包含于拟议的漏斗提交。完整上游回归因应用导入的索引副作用未执行，不能把 72 项称作全项目通过。

另在临时目录仅复制拟提交的 60 个文件，执行同一组漏斗测试：56 项运行、51 项通过、5 项因缺少相邻源项目而明确 skip（原文 `Ran 56 tests in 1.953s; OK (skipped=5)`）。这证明该提交清单的启动装配、包导入、模型资源和测试不依赖工作区其余未提交文件；源公式对照以工作区 72 项无跳过结果为准。临时目录不连接业务库。

### 收尾与提交边界

拟提交六个职责模块的 funnel 子包、相应测试及必要的 tests 包标记；启动只包含 `run/start_funnel.py`、`run/_funnel_packages.py`、已有的 `run/_bootstrap.py` 与 `run/__init__.py`，确保新检出代码不依赖未提交的启动帮助文件。共享帮助文件仅随依赖纳入，本批不改写。

规则文档 AGENTS.md 和仅增加 XGBoost 3.2.0 的 local-dev/requirements.lock 一并列入待审清单。数据库连接仍从用户本机配置读取，不提交 database.json、凭据或运行数据。VPA、采集、部署、社区前端、IDE 配置、其他启动脚本和样本不纳入。状态为开发分支研究组件收尾，完整选股与生产准入仍未完成。
