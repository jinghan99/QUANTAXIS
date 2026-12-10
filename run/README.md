# 当前启动入口（2026-11-02）

## 本批验证（2026-12-01）：前后端启动 + 缺陷修复

### 运行环境（实测可用）

| 项 | 值 |
|---|---|
| 解释器 | 仓库 `.venv/bin/python`（Python 3.11.2，requirements 已安装：tornado 6.6 / pymongo 4.19.0 / pandas 2.3.3） |
| 数据库配置 | `/vol2/1000/docker/mongodb/client.json`（`--database-config`，由启动器校验必须为 192.168.1.35:27017 + authSource=admin） |
| Node | `/var/apps/nodejs_v24/target/bin`（v24.15.0，**不在默认 PATH**） |

```bash
# 后端 127.0.0.1:18089（采集默认开启，dev 16:10 日采集、16:45 canonical QFQ、17:00+ VPA 小时扫描等）
.venv/bin/python -u run/start_backend.py --env dev --host 127.0.0.1 --port 18089 \
  --database-config /vol2/1000/docker/mongodb/client.json
# 前端 0.0.0.0:19091（代理到 18089）
cd frontend && PATH=/var/apps/nodejs_v24/target/bin:$PATH npm run dev
```

就绪判据：`GET /readiness` 返回 `status=ready`、`environment=dev`、`mongodb_server=[192.168.1.35,27017]`。

### 验收三件套（代码更新后必做）

```bash
# 1) 接口测试：后端直连 + Vite 代理两条链路
curl -s -o /dev/null -w "%{http_code}\n" "http://127.0.0.1:18089/readiness"
curl -s -H "Accept: application/json" "http://127.0.0.1:19091/dragon/api/history?limit=3"

# 2) 浏览器测试：Playwright MCP（playwright_* 工具），截图存 .local/evidence/

# 3) CPU / 负载验收（只读；退出码 0 达标）
.venv/bin/python run/check_cpu.py --seconds 10 --watch-quantaxis
```

阈值：1 分钟负载 / 核数 ≤ 1.5；本项目进程 CPU ≤ 200%；`--strict-system` 时系统 CPU ≤ 85%。
规则见仓库根 `AGENTS.md` 第 9.0 节。

### 本批修复

| # | 缺陷 | 位置 | 处理 |
|---|---|---|---|
| 1 | 缠论全部接口 503（`FileNotFoundError`） | `QAFetch/chan/loader.py`、新增 `QASetting/mongo.py` | 读取侧配置统一按「显式参数 → QA_DATABASE_CONFIG → MONGODB_URI → 运行时目录」解析，不再假设 HOME 下存在 database.json；缺失时明确报错，不回退 localhost |
| 2 | `GET /qifi` 500（`KeyError: 0`） | `QIFI/QifiManager.py` | 空账户返回空序列；删除两处调试 `print`；`month_assets_profit` 增加空判断 |
| 3 | `GET /data/collection/overview` 27–57s | `QASU/collection_repository.py` | 移出请求路径的逐周期 `count_documents`（实测单次 119s）；改为 `distinct('type')` 暴露 `period_types`，实测 27s→0.1s（冷启动约 8s） |
| 4 | 漏斗运行被看门狗误杀（`StaleRun`） | `QAStrategy/funnel/tasks.py`、`QASU/funnel/repository.py`、`source_pg_adapter.py` | 看门狗排除刚心跳成功的运行（`exclude_run`）；加载进度回调由每 100 只改为每 10 只 |
| 5 | VPA 扫描把全市场不可用记为 `completed` | `QAStrategy/vpa/scanner.py` | 新增 `_run_status`：存在 `unavailable`/`failed` 即 `partial` |
| 6 | 60 分钟扫描排在其依赖的 canonical QFQ 重建之前 | `QASU/daily_schedule.py` | `vpa_hourly_scan` 由 15:00–23:59 改为 17:00–23:59（16:45 重建之后） |
| 7 | dev 设置 `QUANTAXIS_PORTAL_BASE` 会拿到 HTML | `frontend/vite.config.mjs` | 该变量只用于构建产物；`serve` 阶段忽略并告警 |
| 8 | VPA 60 分钟扫描在写回执前异常中断，接口返回的 `run_id` 查不到运行 | `QAStrategy/vpa/scanner.py` | `universe('60min')` 不再对 109 万条分钟线做全量 `$group`（冷缓存 >30s 直接 ExecutionTimeout），改用 canonical 日线候选集；`minimum_bars` 下移到单证券判断 |
| 9 | 队列扫描失败无任何回执 | `QAStrategy/vpa/scanner.py` | 新增 `_record_failed_run`：异常时补写 `status=failed` 终态运行文档（含异常类型与消息） |
| 10 | 60 分钟数据同一时段被标成 `11:30` 或 `13:00`，规整器只认前者（2026-11-25：1481 只标 11:30、4092 只标 13:00） | `QAData/vpa/intraday.py` | 把 `13:00` 归一到 `11:30` 后再做重复与收盘时间校验；两种标签同时存在仍按重复拒绝 |
| 11 | `GET /chan/hot` 在"计算中"时返回 503，前端显示为错误 | `QAWebServer/chanhandler.py` | warming 改为 202（已受理），仅真正失败才 503 |

新增/扩展测试：`tests/QASetting/test_mongo_config.py`、`tests/QASU/test_collection_overview.py`、
`tests/QAStrategy/funnel/test_watchdog.py`、`tests/QAStrategy/vpa/test_scan_status.py`、
`tests/test_daily_schedule.py::test_hourly_vpa_scan_runs_after_canonical_qfq_rebuild`。

### fnOS FPK（UI 壳包）

```bash
cd ../quantaxis-fpk && PATH=/var/apps/nodejs_v24/target/bin:$PATH bash build.sh
```

- 产物：`/vol2/1000/fn/workspace/fpk/quantaxis/quantaxis-2.1.0-1-x86_64.fpk`（382M）
  sha256 `f6a7df4a4b870de95e2d840054d33f8e1a7909907a8fd22ae576a455b7a0a48f`
- 形态：fnOS 桌面入口 `quantaxis.Application` 为 **iframe 壳**，`gatewayPrefix=/app/quantaxis`、`gatewaySocket=app.sock`；
  `server/proxy.py` 剥前缀后转发静态文件与 API 到 `127.0.0.1:<内部端口>`，后端只监听本机。
- 打包修复：fnOS 版本号只接受整数 `x.y.z[-r]`（原 `2.1.0.alpha2-1` 会被 fnpack 拒绝，alpha2 改写入 desc）；
  打包前对整棵 staging 树 `chmod -R a+rX`，避免 700 的内置解释器/源码在安装后不可执行或不可读。
- 包内实测（解包后直接用包内 Python 与代理跑通）：

```text
./python/bin/python3.12 -V                      → Python 3.12.4
import tornado,pymongo,pandas,apscheduler,qaenv → bundled deps ok
后端 18189 /readiness                            → status=ready, 192.168.1.35:27017
代理 socket GET /app/quantaxis/                  → 200 text/html
                     /portal-config.json         → 200
                     /assets/index-*.js          → 200
                     /readiness, /desk/overview  → 200
```

### 实测证据

```text
GET /readiness                 → {"status":"ready","environment":"dev",...}
40/40 前端使用的 GET 端点返回 2xx（含 /chan/* 7 个、/qifi、/data/collection/overview）
/data/collection/overview      → 冷启动 8.07s、热 0.115s（修复前 27–57s 且超时）
vpa_hourly_scan cron           → hour=RangeExpression(17,23), minute=*/30
前端 npm test                  → 51 文件 / 289 用例通过
前端 npm run build             → vue-tsc + vite 通过
Python 相关测试                → 66 项通过（1 项按环境跳过）
```

### 已知未修项（需另行授权）

- 行情滞后：`stock_day` 最新 2026-11-25，今日 2026-12-01，日线扫描按设计跳过（`snapshot older than closed day`）。补采属于写入。
- 浏览器功能验收：本会话无 Playwright MCP，未做浏览器验收；以上为 HTTP 全链路 + Vite 代理实测。
- `stock_day_qfq` 仍并存历史快照（`dev-qfq-canonical` 之外约 1345 万行旧快照 `63a962c4…`），清理需单独确认。


前端源码统一为本仓库 `frontend/`，不依赖相邻项目目录。

```text
npm --prefix frontend ci
npm --prefix frontend run dev
npm --prefix frontend test
npm --prefix frontend run build
python run/start_portal.py --profile fnos-dev --nginx <nginx绝对路径> --mime-types <mime.types绝对路径>
```

Vite 默认 19091；Nginx 统一入口默认 19090（当前仅支持 fnOS 与 35 两套 profile）。`run/start_frontend.py`、`run/start_navigation.py` 和 local-dev 下的旧前端路径均转交 start_portal，参数以 `--help` 为准；旧 --source、--backend-port 等社区参数不再支持，旧 PyCharm 8080 配置已移除。首次安装第三方依赖按本仓库锁文件执行，node_modules/dist 不提交。

后端入口仍为 `run/start_backend.py`，目标 18089；运行会加载原认证配置，启动副作用按后端说明及授权执行。此批没有启动、重启或迁移后端，旧开发后端的现存运行状态不等于新目标端口验收。旧 WSL prod、社区前端服务及本机生产快照入口已退役；Windows/PyCharm 的配置与脚本已删除（2026-12-10），local-dev 下仅保留转交 start_portal 的兼容入口。

新增数据维护入口（2026-11-09）：

```bash
# 从已存 RAW 重建连续前复权规范快照；--write 才落库
/home/jinghan/.venvs/quantaxis/bin/python run/sync_canonical_qfq.py --all --write --workers 4
# 全市场日线 VPA 扫描；--write 才保存扫描回执
/home/jinghan/.venvs/quantaxis/bin/python run/run_vpa_daily_scan.py --write --workers 4
```

`--enable-collection` 在 dev 默认开启；只有 `QA_ENABLE_DAILY_COLLECTION_JOB=1` 才注册并执行 16:10 日采集与 20:00–23:59 的 VPA 扫描检查。未开启 flag 的进程不会自动写行情或扫描。

无需业务导入的验证：`python -I -B -S -m unittest discover -s tests -p test_portal.py`、同样方式运行 test_navigation.py。test_run_launchers.py 需要既有 Python 环境及仓库根路径，须用受控回归命令运行。旧 combined smoke 脚本已退役，不会再启动业务服务。

## 本批验证（2026-11-02）

- Windows 与 Ubuntu：前端组件测试各 16/16、TypeScript 检查与 Vite 构建通过；仅门户/兼容入口/参数配置的 Python 测试各 28/28 通过。未运行漏斗或采集测试，未改动策略源码、参数、模型和测试。
- 从本批 Git 暂存内容导出的独立目录，在没有 QUANTAXIS 业务源码和相邻工程的情况下，按 package-lock 离线安装成功，前端 16/16、构建及门户/入口 Python 28/28 通过。原文见本次聊天工具输出；导出清单位于本机 validation/frontend-index-20261102T141651938906Z/export-manifest.json。
- Windows Node 22.20.0 的干净安装对 abbrev@5.0.0、nopt@10.0.1 出现 EBADENGINE：声明要求 ^22.22.2、^24.15.0 或 >=26.0.0。测试/构建虽通过，不能据此宣称该版本满足全部依赖声明。统一 Node 26.12.0 的 Windows 独立运行时与版本约束变更已提出，等待单独确认。
- Ubuntu 19090 首页及新 JS 资产 HTTP 200，资产 SHA256 为 396a9e37870a2f5f1eeb3bbd0b0d6c624564f274c8c25aabe9ba9977daa60a4c；公开配置 HTTP 200 且仅含 environment/label/strategies。只检查门户和资产，没有请求策略工作台或业务 API。原 Nginx PID 保持不变。
- 35 的新 Compose 配置只读校验通过，没有构建、启动或部署。Codex Chrome 不可用，应用内浏览器验收尚待用户确认，不能记录为已完成浏览器验收。
- Git 只暂存本批前端、入口、部署及对应测试；漏斗相关更改保留给负责该策略的 agent。仓库整体依赖自包含与策略链路验收不由本批局部通过替代。没有 commit、push 或部署。

## 历史记录（保留原文）

下文是旧入口与此前验证记录，社区和静态导航操作已经退役，不作为当前使用说明。

# Windows / Linux 启动

当前统一门户主要在 Ubuntu 独立检出 `/home/jinghan/workspace/QUANTAXIS` 开发，Vue 3 + Element Plus 的 Vite 服务为 19091，Ubuntu Nginx 提供 19090；Windows 入口保留兼容。实际命令、环境隔离、当前上游依赖及未完成发布项见 [frontend/README.md](../frontend/README.md)。下文后端/原社区入口继续保留，不代表后端已完整迁到 Ubuntu。

两个入口都使用 Python 3.11，在项目根目录执行。它们不会安装依赖、停止其他服务、改换空闲端口或启动行情采集。

Windows（两个 PowerShell / PyCharm Run 窗口分别运行）：

```powershell
cd E:\PycharmProjects\QUANTAXIS
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe run\start_backend.py
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe run\start_frontend.py
```

Linux（已经安装项目依赖的 Python 3.11 环境）：

```bash
cd /path/to/QUANTAXIS
python run/start_backend.py --env dev
# 另开一个终端
python run/start_frontend.py --env dev --source /path/to/qamazing_community
```

dev 后端默认 `127.0.0.1:18089`，前端默认监听 `0.0.0.0:19091`（Vite；本机访问 `127.0.0.1:19091`，内网设备用本机 IP 访问）。**开发环境只需要这两个端口**：漏斗与 VPA 的 HTTP 适配器在 18089 进程内挂载；旧策略 HTML 页面与独立启动器已移除。

当前运行的 Windows 服务仍可能来自旧入口，重复运行会端口冲突。先按已确认范围停止对应旧进程再使用新入口，不要同时运行两份。当前脚本不会替你杀进程。

## 统一策略导航（本机 19090）

新门户工程为 [`frontend/`](../frontend/README.md)，采用 Vue 3 + Element Plus + TypeScript + Vite，左侧导航、右侧 iframe。开发服务 19091；构建产物由 Nginx 在 19090 提供，并代理漏斗/VPA 的原路径。配置、启动、验证与回退见 [`deploy/navigation/`](../deploy/navigation/README.md)。本机 Nginx 验收状态以该说明和前端 README 的最新记录为准；不代表 35 已部署。

下面的 Python 静态导航入口及其验证记录作为历史与回退保留。新门户和旧导航不能同时占用 19090；入口切换须核验并只停止对应进程。

```powershell
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe -I -B -S run\start_navigation.py
```

浏览器打开 http://127.0.0.1:19090/ （或 `/index.html`），可进入漏斗研究工作台和 VPA 研究工作台；两者由 18089 主后端提供，不再分别占用 18091/18092。链接在新标签页打开，导航页保留。默认只监听 `127.0.0.1`；`--port` 可明确修改端口，端口占用时直接报错，不自动换端口或停止其他服务。

页面资源为 `QUANTAXIS/QAWebServer/web/index.html`。本入口只使用 Python 标准库，不导入 QUANTAXIS、不加载数据库配置、不创建索引，也不自动启动目标服务或执行采集、策略及交易。`-I -B -S` 隔离 Python 启动环境，避免加载项目外的 site 启动钩子。目标地址为当前本机开发入口，不代表 35 部署能力。

导航显示“服务状态：未检测”，不以链接存在证明服务或数据就绪。目标服务需分别启动；既有 8080 首页、策略 API 和启动方式不变。策略仍处于研究阶段，业务与准入状态以各工作台及其证据为准。

独立测试（临时本机端口，只测导航 HTTP，不访问业务库或调用目标策略）：

```powershell
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe -I -B -S -m unittest discover -s tests -p test_navigation.py -v
```

验收标准：`/` 与 `/index.html` 正确显示中文及三个入口；HEAD 无正文、未知路径返回 404、POST 不执行任务，链接打开正确页面。停止导航进程可在其终端按 Ctrl+C；不影响 8080 或其他策略服务。回退只撤回本批导航文件与本文档增量，保留其他未提交工作。

2026-11-02 验证记录：上述独立测试 8/8 通过（原文见本次聊天工具输出）；Windows 导航进程已启动，监听 `127.0.0.1:19090`。Codex Chrome 已核对首页布局、中文和三个入口的实际点击：漏斗/VPA 工作台可见，社区入口到达原登录页，导航保留在原标签页。服务日志原文为 `%TEMP%/quantaxis-navigation-19090-20261102-101700.stdout.log` 与同前缀 `.stderr.log`。本批未做社区登录后功能、策略业务完整性、项目全量回归、PyCharm 或生产部署验证；未配置开机自启。

## PyCharm

解释器：`C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe`。工作目录：项目根目录。

- 后端脚本：`run/start_backend.py`，参数 `--env dev --port 18089`。
- 前端脚本：`run/start_frontend.py`，参数 `--env dev --port 8080 --backend-port 18089`。
- 共享运行配置在 `.run/` 中，名称为 `QUANTAXIS Backend 18089`、`QUANTAXIS Frontend 8080`。

后端显式调用 `_bootstrap.py`，在导入 QUANTAXIS 之前加载数据库配置，不依赖名为 `sitecustomize` 的模块。普通终端与 PyCharm 均应使用此入口；`QUANTAXIS/__main__.py` 仍是交互 CLI。

## 数据库与参数

配置优先级：`--database-config` > `QA_DATABASE_CONFIG` 文件 > `MONGODB_URI` > 当前系统运行目录内的 `database.json`。Windows 运行目录默认为 `%LOCALAPPDATA%/quantaxis-local`；Linux 默认为 `~/.local/share/quantaxis-local`，可用 `QA_RUNTIME_DIR` 明确指定。

配置文件格式为 `{"uri":"mongodb://<user>:<password>@192.168.1.35:27017/?authSource=admin&serverSelectionTimeoutMS=5000&connectTimeoutMS=5000"}`。使用已有真实连接文件；缺失或不符合 35 服务器、认证要求时立即报错，不回退本机 MongoDB。启动会核验/创建既有索引，正式行情不会由这两个入口自动下载或覆盖。

前端直接服务官方编译产物，没有 npm 构建。默认查找项目相邻目录 `qamazing_community`，也可传 `--source`。首次准备依赖可能需要联网；缓存目录为运行目录下的 `vendor/`。API 转发失败会显示真实 HTTP 错误。

```bash
python run/start_backend.py --help
python run/start_frontend.py --help
python run/start_backend.py --database-config /path/to/database.json --port 18089
python run/start_frontend.py --host 127.0.0.1 --port 8080 --backend-host 127.0.0.1 --backend-port 18089
```

后端 `--env prod` 关闭调试与自动重载，调度集合为 `jobs_prod`；dev 为 `jobs_dev`。prod 部署按 `deploy/35/README.md`，必须先经测试、确认合并到 master，再在 35 部署。

## 漏斗源快照研究扫描（CLI）

在 MongoDB 四层输入加载完成前，可用显式源 PostgreSQL 快照做有界研究扫描：

```powershell
$env:QA_SOURCE_PG_DSN = 'host=<source-pg-host> port=15432 user=<user> password=<password> dbname=stock'
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe run\start_funnel_scan.py --as-of 2026-10-30 --limit 500 --board-flow-mode member_aggregate
```

输出写入 `samples/funnel/<run_id>/result.json` 与 `summary.md`。该入口只读源库、只写本地研究证据，不启动 Web 服务、不写行情库、不下单。2026-10-30 研究结果为 490 个候选、18 个 watch、0 个 buy，状态 `partial`；数据口径与限制见 `QUANTAXIS/QAStrategy/funnel/README.md`。

MongoDB 冻结输入快照（隔离集合，不改行情库）：

```powershell
# 写入快照（需要源 PostgreSQL 研究 DSN）
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe run\write_funnel_input_snapshot.py `
  --as-of 2026-11-02 --limit 500 --snapshot-id funnel-input-2026-11-02-parity-v1 --replace `
  --board-flow-mode member_aggregate

# 从快照扫描
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe run\start_funnel_mongo_scan.py `
  --snapshot-id funnel-input-2026-11-02-parity-v1
```

集合为 `funnel_input_snapshots`、`funnel_input_stocks`；同一快照扫描与源 PG 快照扫描的 493 个候选在 `signal/scores/reasons` 上 0 差异。快照路径不读取/覆盖共享 `stock_day`、`stock_day_qfq`。

板块资金采集（显式源，不自动 fallback）：

```bash
python run/collect_board_flow.py --source sina --board-types industry,concept --limit 100
python run/collect_board_flow.py --source eastmoney --board-types industry,concept --limit 100
```

写入 `board_flow_runs`、`board_source_snapshots`、`board_flow_snapshots`；不修改行情集合。漏斗默认 `--board-flow-mode snapshot`，未匹配板块显式跳过；源 parity 需显式 `--board-flow-mode member_aggregate`。

## MongoDB 原生漏斗数据采集

```bash
# RAW/QFQ 260 根窗口；独立 funnel_bars，不改写 stock_day/stock_day_qfq
python run/collect_funnel_bars.py --start-date 2025-09-01 --end-date 2026-11-03 --workers 8

# Sina 板块定义、当前成员、真实资金流
python run/collect_board_data.py --source sina --board-types industry,concept

# Tencent 基准
python run/collect_benchmark.py --benchmark tencent:sh_comp --start 2025-09-01 --end 2026-11-03

# TDX 财务（8 个季度）
python run/collect_financial.py --source tdx --count 8

# Mongo 原生漏斗扫描，不连接 PG
python run/start_funnel_scan.py --source mongo --as-of 2026-11-03 --limit 6000 \
  --board-flow-mode snapshot --board-flow-source sina \
  --technical-window 0 --technical-minimum-bars 200 \
  --profile-mode computed --volume-ratio-mode kline \
  --fundamental-mode external --decision-time 2026-11-03T23:59:00+08:00

# 收盘后自动核验指定交易日并重跑扫描
python run/verify_scheduled_day.py --date 2026-11-04 --wait
```

集合：`funnel_bars`、`funnel_bar_snapshots`、`funnel_board_definitions`、`funnel_board_memberships`、`funnel_benchmark_klines`、`funnel_financial_reports`，以及既有 `board_flow_snapshots`。

定时任务由 `QUANTAXIS/QASU/daily_schedule.py` 注册；后端以 `QA_ENABLE_DAILY_COLLECTION_JOB=1` 启动时启用：

- 16:10 日线增量（TDX universe，仅当天）
- 16:20 板块定义/成员/资金流
- 16:25 Tencent 基准
- 16:30 TDX 财务
- 16:45 漏斗 RAW/QFQ 420 天快照

## 策略研究 UI

```bash
# 开发环境只需要 18089 主后端 + 19091 主前端
python run/start_backend.py --port 18089 --enable-collection \
  --database-config /home/jinghan/.local/share/quantaxis-local/database.json
npm --prefix frontend run dev
```

漏斗与 VPA 的 HTTP 适配器由 18089 的 `mount_strategies()` 挂载。`run/start_funnel.py` 与 `run/start_vpa.py` 仅保留为独立调试入口，日常开发不再启动。龙头战法（`dragon`）同样通过 `mount_strategies()` 挂载，接口前缀 `/dragon/api/`。

项目级行情日历刷新（迁移自千股千策的 `trading_days`/AKShare 接口；VPA 等模块共享）默认只校验，`--write` 才写 MongoDB 的 `trading_calendar_days` / `trading_calendar_snapshots`（无 JSON）；写入前逐年核对官方休市区间，不一致拒绝写入。查询接口为 `GET /data/calendar?market=SH&start=1990-12-19&end=2026-12-31`。刷新命令：

```powershell
/home/jinghan/.venvs/quantaxis/bin/python run/update_trading_calendar.py --source-db E:/PycharmProjects/thousand-stock-strategies/backend/data/sqlite/trading_calendar.db --start-year 1990 --end-year 2026 --write
```

- 统一导航：`http://127.0.0.1:19091/`
- 漏斗列表：`http://127.0.0.1:19091/strategies/funnel/`
- 漏斗详情：`http://127.0.0.1:19091/strategies/funnel/runs/{run_id}`
- VPA：`http://127.0.0.1:19091/strategies/vpa`
- 18089 是 API/采集/调度与策略 HTTP 适配器；19091 是统一前端开发服务。开发环境不再使用 18091/18092。
- 漏斗默认走 `MongoLiveFunnelInputs`，preflight/load 均只读 MongoDB，不连接 PG；缺数据显式 `unavailable`。
- 运行日志写入 `funnel_scan_logs`，详情页通过 `/api/runs/{id}/logs` 增量读取和 SSE 流式展示。

## 本机常驻实例与重启约定（2026-11-06 快照）

本机只跑一个后端和一个前端，后续只能在这两个实例上原地重启，不新开端口、不并行起第二个实例。下表的 PID 与日志路径是 2026-11-06 核对的实际快照，**每次重启前必须重新查询，不能照抄 PID**。

| 角色 | 监听 | 启动命令 | 日志 | 验证 |
| --- | --- | --- | --- | --- |
| 后端 Tornado | `127.0.0.1:18089` | `QA_ENABLE_DAILY_COLLECTION_JOB=1 nohup /home/jinghan/.venvs/quantaxis/bin/python run/start_backend.py --env dev --host 127.0.0.1 --port 18089 --enable-collection` | `/tmp/opencode/backend-18089.log` | `curl` 后端 `GET /` → 200 |
| 前端 Vite | `0.0.0.0:19091`（本机 `127.0.0.1:19091`） | `npm --prefix frontend run dev`（`frontend/package.json` 已固化 `vite --host 0.0.0.0 --port 19091 --strictPort`） | `/tmp/opencode/frontend-19091.log` | `curl` 前端 `GET /` → 200 |

重启步骤：

```bash
# 1. 查实际 PID（不要照抄上表）
ss -tlnp | grep -E '18089|19091'

# 2. 停止：后端停 start_backend.py 主进程；前端停 npm run dev 及其 vite 子进程
kill <后端PID>
kill <npm-run-dev-PID> <vite-PID>

# 3. 用上表同一命令原样拉起，不换端口、不换 --env
cd /mnt/e/PycharmProjects/QUANTAXIS
QA_ENABLE_DAILY_COLLECTION_JOB=1 nohup /home/jinghan/.venvs/quantaxis/bin/python \
  run/start_backend.py --env dev --host 127.0.0.1 --port 18089 --enable-collection \
  > /tmp/opencode/backend-18089.log 2>&1 &
npm --prefix frontend run dev > /tmp/opencode/frontend-19091.log 2>&1 &
```

- 端口被占用时前端 `--strictPort` 与后端 `validate_port` 直接报错，不会静默换端口；报错说明旧实例没停干净，先查 PID，不要改端口绕开。
- 不传 `--enable-collection` 会丢采集路由与索引登记；不设 `QA_ENABLE_DAILY_COLLECTION_JOB` 会丢工作日日线增量等定时作业（交易日历作业仍注册）。缺任一项都不是「原地重启」，不得作为当前实例的重启方式。
- 重启后核对：两路 `GET /` 均返回 200；后端日志出现 `Scheduler has been started`、`Strategy adapter funnel: mounted`、`Strategy adapter vpa: mounted`、`QUANTAXIS dev API: http://127.0.0.1:18089`；前端日志出现 Vite ready 与 19091 监听。
- 纯前端源码改动由 Vite 热更新，不需要重启前端；只有 `package.json`、`vite.config` 或依赖变化才重启。
- 生产 `192.168.1.35:18089` 是独立部署，不在本机重启范围内。

## 有界日线采集 API（显式启用）

```powershell
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe run\start_backend.py --enable-collection
$body = @{start_date='2026-01-01';end_date='2026-10-30';securities=@('SH:600000','SZ:000001');mode='full'} | ConvertTo-Json
$task = Invoke-RestMethod http://127.0.0.1:18089/data/collection/tasks -Method Post -ContentType application/json -Body $body
Invoke-RestMethod "http://127.0.0.1:18089/data/collection/tasks/$($task.task_id)"
Invoke-RestMethod "http://127.0.0.1:18089/data/collection/tasks/$($task.task_id)/items?offset=0&limit=100"
# 取消：POST /data/collection/tasks/{task_id}/cancel
# 恢复：POST /data/collection/tasks，JSON 为 {"resume_from":"旧任务ID"}
```

Linux 启用参数相同。只有新入口传入 `--enable-collection` 才注册路由、创建本批索引；旧 WSL 服务不注册采集接口。现有前端只代理 GET，POST 直接请求后端 18089。

省略 `securities` 表示申请全 A 股：先核验来源覆盖，无法证明沪深北、历史证券身份或交易日覆盖时返回终态 `unsupported`，不写市场数据。提交 HTTP 202 仅代表排队；查询任务和逐证券回执判断结果。TDX 当前证券列表不能证明历史完整股票池，不能绕过这个门槛把沪深下载说成全 A 股成功。

`full` 重取指定窗口，`incremental` 同样核验窗口并补入缺失记录；二者都不删除、不覆盖旧值。已存在且哈希一致的 RAW/除权记录跳过，冲突报错保留原值。每次 QFQ 保存独立快照，`anchor` 为该股窗口内最后一条真实日线日期，`requested_end_date` 保留请求结束日；不推断停牌/退市原因，不补造锚点后的 bar。原始成交量/额不复权；关键事件字段缺失时不生成 QFQ。QFQ 复用 QAData 算法并记录版本，不承诺与腾讯一致，也不是 PIT 回测准入。

日期接受 YYYY-MM-DD、起止有序且不晚于可能已收盘日，窗口最多 3660 天；年份默认值不是历史下限。证券必须写市场和代码，1～10000 个、不能重复。逐证券回执分页 limit=1～200。线程限额：1 个采集任务、2 个 HTTP 数据库工作线程；源连接超时 3 秒，下载最多尝试 3 个已配置 TDX 节点，日线最多 20 页；不静默切换来源。任务全局唯一活动键阻止本接口并发重复采集。

MongoDB 集合：既有 stock_list/stock_day/stock_xdxr；新增 stock_day_qfq、market_data_tasks、market_data_task_items。任务进度持久化；原始响应 gzip、哈希清单和 receipt.json 保留在 `samples/collection/<task_id>/`。任务终态包括 completed/partial/failed/cancelled/unsupported/interrupted；partial 的样本完整性通过不代表全市场完整。恢复会新建关联任务，重新核验来源和幂等写入，保留旧记录；进程异常退出的活动任务须显式取消，在同机确认原进程已不存在后标记 interrupted，不自动抢锁。

### 定时增量更新（显式启用）

默认**不注册任何定时任务**。只有同时传入 `--enable-collection` 并设置 `QA_ENABLE_DAILY_COLLECTION_JOB=1`（也接受 `true`/`yes`），启动时才会注册 5 个工作日任务（Asia/Shanghai）：16:10 日线增量（仅当天）、16:20 板块/资金流、16:25 基准、16:30 财务、16:45 `funnel_bars`。也可以不启动 Web 服务，直接运行专用调度入口：

```bash
python run/run_funnel_scheduler.py
```

```powershell
$env:QA_ENABLE_DAILY_COLLECTION_JOB='1'
& C:\Users\jinghan\miniconda3\envs\quantaxis\python.exe run\start_backend.py --enable-collection
```

```bash
QA_ENABLE_DAILY_COLLECTION_JOB=1 python run/start_backend.py --enable-collection
```

- 任务 id 固定为 `stock_daily_incremental`，`replace_existing=True`，重启不会产生重复 job；`coalesce=True`、`max_instances=1`、`misfire_grace_time=3600` 防止补跑堆积和重叠。
- 每次触发只提交一个 `mode=incremental` 的请求，窗口为「当天-10 天」到当天；证券列表取自 `stock_list`（此前成功采集写入的已核验 `market:code` 身份），为空或超过 10000 条时直接返回 `unavailable` 并写日志，不提交任务。重复日期由幂等写入跳过，既不删除也不覆盖。需要改回看天数或触发时间时，当前只能改 `QUANTAXIS/QASU/daily_schedule.py` 的默认参数，没有额外环境变量。
- 首次使用前必须先至少成功采集一次，否则 `stock_list` 为空，定时任务只会报 `unavailable`；省略 `securities` 的全市场请求在覆盖核验未通过时是终态 `unsupported`，不能当作定时任务的输入。
- 已有活动任务（`active_key` 唯一索引）时本次直接返回 `skipped` 并写日志，不排队；没有绑定 manager 的进程返回 `unavailable`。
- `stock_min` 除 partial 唯一索引外还维护非唯一 `market_code_type_datetime` 索引：采集查询不带 `source` 时，partial 索引不可用，会退化为按 `type` 全量扫描，单只证券写入从毫秒级恶化到百毫秒级，导致 60 分钟全市场任务无法在次日调度前完成。该索引由 `CollectionRepository.initialize()` 幂等创建。
- 增量任务逐证券写入时若发现库内已有行与本次源响应不一致（旧文档形状或源修订），会对该证券的请求窗口执行一次覆盖重建并读回校验，同时在任务 `reasons`、item `reconciled` 和证据目录 `security_reconciled.jsonl` 记录；不再把该证券留到第二次 repair 才更新。日线发生覆盖时会强制重建该证券的 canonical QFQ。
- 后端启动时执行孤儿任务恢复：`queued/running/saving` 任务的 owner host 为当前主机且 owner PID/进程启动时间已失效时，标记为 `interrupted`、中断未完成 items、清理 `active_key`。最近 48 小时内、非取消的孤儿任务自动以 `mode=full` 重建 repair（最多 3 个，repair 链深度最多 3），避免重启后永久卡住同周期采集。实际恢复结果写入启动日志和任务回执。
- 查询已注册任务：`GET /scheduler/query`；任务执行结果仍以 `market_data_tasks` 和 `samples/collection/<task_id>/receipt.json` 为准，cron 触发成功不代表采集成功。
- 不设置该变量时行为与之前完全一致；dev 与 prod 共用同一业务库但调度集合分开，不能两端同时开启。
- 关闭开关后重启（仍带 `--enable-collection`）会主动删除已持久化的 `stock_daily_incremental`，避免开关关闭后任务仍在后台触发；删除只针对这一 job id。

### 驾驶舱接口（只读）

后端启动即注册以下只读接口，供 `frontend/` 驾驶舱使用；它们不写行情、不建索引、不改任务：

```bash
curl "http://127.0.0.1:18089/desk/overview"
curl "http://127.0.0.1:18089/desk/securities?query=000001&limit=5"
curl "http://127.0.0.1:18089/desk/kline?security=SZ:000001&start=2026-08-01&end=2026-11-04&adjust=qfq"
```

- `GET /desk/universe` 返回全部已采集证券，供手工采集请求使用；`POST /desk/funnel-jobs` 手动运行 board/benchmark/financial 数据任务。
- `GET/POST /desk/accounts...` 提供手工建账、资金调整与持仓管理（研究记账，不是真实交易）；详见 `QUANTAXIS/QASU/desk/README.md`。

信号消息中心（2026-11-15 起，新增集合 `signal_messages` / `signal_settings` / `signal_deliveries`）：

```bash
curl "http://127.0.0.1:18089/signals/messages?limit=20"
curl "http://127.0.0.1:18089/signals/settings"
curl -X POST -H 'Content-Type: application/json' -d '{"trigger":"manual","dry_run":true}' \
     http://127.0.0.1:18089/signals/refresh
curl -X POST -H 'Content-Type: application/json' -d '{"all":true}' \
     http://127.0.0.1:18089/signals/read
```

- 只在投递（`POST /signals/refresh`，或工作日 18:20 / 21:40 定时任务）时写入 `signal_messages`；
  日常读取与驾驶舱轮询不改数据。
- `dry_run=true` 只收集并返回回执，不写消息、不写回执。
- 定时任务 `signal_delivery_evening` / `signal_delivery_late` 属于 dev 采集任务组，
  `--disable-collection` 或 `unregister_daily_collection` 时一并移除。
- 边界与集合契约见 `QUANTAXIS/QAStrategy/signals/README.md`、`QUANTAXIS/QASU/signals/README.md`。
- `adjust=qfq`（默认）读取 `stock_day_qfq` 的采集快照；快照未覆盖请求窗口时响应 `coverage=partial` 并给出 `snapshot_coverage`，界面必须提示，不能当作完整覆盖。
- 没有 QFQ 快照时返回 `503 unavailable`，不回退不复权。
- 详细契约见 `QUANTAXIS/QASU/desk/README.md`。

### 统一前端与策略（19091 / 19090）

`frontend/` 已重写为 Vue 3 驾驶舱：驾驶舱、行情 K 线（默认前复权）、账户分析、采集任务、系统状态，以及漏斗/VPA 研究工作台入口。默认前复权、卡片布局、左侧导航、抽屉详情，≤900px 响应式。开发：`npm --prefix frontend run dev`（19091）；构建：`npm --prefix frontend run build`。Vite 与 Nginx 都把 `/desk`、`/data/collection`、`/scheduler`、`/readiness`、`/qifi*` 代理到后端 18089。

### TDX 官方日线包与历史证券

Windows 任务回执使用独立临时文件，写入并 flush/fsync 后原子替换。仅对 WinError 5/32/33 有限重试（最多 8 次）；持续失败保留临时文件并明确标记失败，不删除原回执或掩盖原始任务错误。旧失败任务及证据保持不变，续采可按未成功证券清单创建新任务。

POST 请求可显式增加 `"source_mode":"tdx_archive"`；省略该字段仍使用原有 TDX 协议，不静默切换。获取层使用 `https://data.tdx.com.cn/vipdoc/hsjday.zip`，保留原始包及 SHA256、ETag、Last-Modified、ZIP 成员路径/CRC；除权仍请求 TDX。原始包在 `samples/tdx-archives/<version>/` 缓存并排除 Git，下载中断保留 `.part` 供同版本续传，不删除旧版本。

`.day` 只读取原始字节，不解压到任意路径；股票身份来自包内市场路径和文件代码。窗口外无记录的文件明确登记排除原因，历史名称缺失显示为 null，不用当前名称冒充历史名称。价格整数除 100、成交量股数除 100 转为手、成交额保留元，再经过同一套 OHLC/日期/重复校验。获取归 QAFetch，保存/任务归 QASU，公式复用 QAData，HTTP 归 QAWebServer；这属于通用行情能力，不复制到各策略包。

包内身份不等于完整 PIT 股票池；省略证券列表的严格覆盖预检仍会报告未核实项。实际补采按源清单明确指定证券，源文件、逐证券回执、RAW 与 QFQ 读回共同核对。任务 `endpoint` 在 archive 模式下为包含 RAW 包来源及除权节点的对象；协议模式保留原节点列表。测试运行按本轮用户要求跳过，运行结果与剩余数据缺口单独记录，不把下载完成称为入库完成。
