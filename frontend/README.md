# 统一前端：量化驾驶舱（2026-11-04 重写）

唯一前端源码是本仓库的 `frontend/`，采用 Vue 3 + Element Plus + TypeScript + Vite + Vue Router + lightweight-charts。当前版本是自研的本地量化驾驶舱，不复用旧社区的构建产物，也不再只有两个 iframe 入口。

## 目录规范

```
frontend/src/
  app/                 # 外壳、路由、运行时配置、全局样式、侧栏
  shared/              # 跨模块：api/client、通用组件、composables、格式化
  views/
    cockpit/ market/ accounts/ collection/ system/
    strategies/
      funnel/          # FunnelView / FunnelRunView / FunnelStockView / FunnelModelsView
      vpa/             # VpaView
  api/
    market/ accounts/ collection/ system/
    strategies/funnel/ strategies/vpa/
  components/
    market/ accounts/ collection/   # 模块私有组件
```

策略页面必须位于 `views/strategies/<strategy_id>/`，API 位于 `api/strategies/<strategy_id>/`，`strategy_id` 与后端一致。每个策略目录带 README。完整约束见 [`AGENTS.md`](./AGENTS.md)。

## 页面

| 路由 | 页面 | 数据来源 |
| --- | --- | --- |
| `#/` | 驾驶舱（含最近信号消息） | `/desk/overview`、`/data/collection/tasks`、`/scheduler/query`、`/readiness`、`/qifi*`、`/signals/messages` |
| `#/market` | 行情 K 线（默认前复权） | `/desk/securities`、`/desk/kline` |
| `#/accounts` | 账户分析（列表 + 抽屉：资金曲线 / 月度盈亏 / 成交 / 持仓） | `/qifis`、`/qifirealtime`、`/qifi` |
| `#/collection` | 采集任务与逐证券回执 | `/data/collection/tasks...` |
| `#/system` | 后端 / 数据库 / 调度 / 研究工作台状态 | `/readiness`、`/desk/overview` |
| `#/system/signals` | 信号管理（渠道/类型开关、投递范围、回执、消息预览） | `/signals/settings`、`/signals/messages`、`/signals/refresh`、`/signals/read` |
| `#/strategies/funnel` | 漏斗选股（预检、扫描、记录、个股、模型） | 18089 `/strategies/funnel/api/*` |
| `#/strategies/funnel/runs/:id` | 扫描详情（候选、日志、取消） | 同上 |
| `#/strategies/funnel/stocks/:security` | 个股快照 K 线与漏斗时间线 | 同上 |
| `#/strategies/funnel/models` | 模型版本与激活 | 同上 |
| `#/strategies/vpa` | VPA 量价研究（图表、回放、事件、特征、运行） | 18089 `/vpa/api/*` |

## 设计与交互约定

- 深色彭博风配色，A 股语义：**红涨绿跌**（`--color-up` / `--color-down` 已按 A 股对调）。
- 全局设计令牌在 `src/app/styles/tokens.css`，布局与通用类在 `src/app/styles/global.css`；页面只使用令牌，不写零散色值。
- 卡片面板、等宽数字、左侧导航、抽屉详情；≤900px 侧栏收起为抽屉菜单，卡片单列，表格内部横向滚动。
- 共享组件在 `src/shared/components/`（含 `SecurityTag`：证券代码 + 名称、点击进入详情）；模块组件在 `src/components/<module>/`（`SecurityPicker`、`AccountDrawer`、`TaskDrawer`）；数据加载统一走 `useAsync` + `src/shared/api/client.ts`，不重复写 fetch/错误处理。

## 开发与验证

- 开发：只需要 **19091（前端）+ 18089（后端）** 两个端口。`npm --prefix frontend run dev` 启动前端；Vite 把 `/desk`、`/data/collection`、`/scheduler`、`/readiness`、`/qifi*`、`/signals/*`、`/strategies/*`、`/vpa/api/*` 全部代理到后端 18089。策略适配器在主后端进程内挂载，不再需要 18091/18092。
- 验证：`npm --prefix frontend test`（Vitest，33 项）、`npm --prefix frontend run build`（vue-tsc + Vite）。
- Node 版本仍以 `package.json` 的 `engines` 为准；当前 Windows 机器使用 Node 22.20.0 时会出现 `abbrev`/`nopt` 的 EBADENGINE 警告，测试与构建均通过。
- 统一入口：`run/start_portal.py --profile windows-dev|ubuntu-dev --nginx <nginx> --mime-types <mime.types>`，默认 19090；Nginx 新增 `/desk`、`/data/collection`、`/scheduler`、`/readiness`、`/qifi*` 到后端的代理。
- 发布：`frontend/Dockerfile` 从本仓库源码和 `package-lock.json` 构建；35 部署仍须遵循 dev 验证、master 发布及单独部署授权。

## 上一版约定（2026-11-03，保留原文）

唯一前端源码是本仓库的 `frontend/`，采用 Vue 3、Element Plus、TypeScript 和 Vite。旧社区客户端及其生产快照已退役，门户只提供两个策略工作台入口，不迁移旧社区的账户和回测界面。首页不自动加载工作台，不触发业务任务。

- 开发：先按下文选择 Node 26.12.0，再从仓库根目录执行 `npm --prefix frontend ci --engine-strict --no-audit --no-fund` 和 `npm --prefix frontend run dev`，默认 19091。
- 验证：`npm --prefix frontend test`、`npm --prefix frontend run build`。Windows 和 Ubuntu 验收均使用 Node 26.12.0 / npm 11.20.0。
- 统一入口：`run/start_portal.py --profile windows-dev|ubuntu-dev --nginx <已安装的nginx路径> --mime-types <mime.types路径>`，默认 19090。查看 `run/README.md`。Python 入口只导入标准库，不初始化策略或数据库。
- 发布：`frontend/Dockerfile` 从本仓库源码和 `package-lock.json` 构建独立 Nginx 镜像。35 部署仍须遵循 dev 验证、master 发布及单独部署授权。
- 三环境配置位于 `deploy/navigation/environments/`；公开配置仅含 environment、label、strategies，不再包含社区 URL。策略路由与 API 代理保持既有契约；未部署服务继续显式不可用。
- 源码、模型工件、依赖锁和启动部署文件应由本仓库 Git 管理；node_modules、dist、虚拟环境、认证配置及运行证据不作为源码提交。第三方 Python/Node 包按锁文件安装。漏斗源码、模型、参数及其对照测试由负责该策略的 agent 维护，本批未改动。

## Node 版本及浏览器验收（2026-11-03）

根目录 `.nvmrc`、前端 `package.json` 和 `package-lock.json` 的根包条目统一声明 Node 26.12.0，与 Docker 构建版本一致。依赖包版本、下载地址和完整性哈希未变化。

- Ubuntu：从仓库根目录用 nvm 执行 `nvm use`，并核对 `node -v`。
- Windows：使用 [官方 x64 便携包](https://nodejs.org/dist/v26.12.0/)；下载后与同目录 `SHASUMS256.txt` 核对。已验收的便携版位于 `%LOCALAPPDATA%/quantaxis-local/tools/node-v26.12.0-win-x64`。在运行前端命令的 PowerShell 窗口将该目录临时加到 `PATH` 最前面，再调用该目录的 `npm.cmd`；无需修改用户或系统的 PATH。

两端分别从 Git 暂存的前端源码及本批版本文件导出到独立目录，执行 `npm ci --engine-strict --offline`、前端测试及构建。两端安装均通过且无 EBADENGINE，各通过 16 项测试和 TypeScript/Vite 构建；生成的 JS SHA256 一致，为 `396a9e37870a2f5f1eeb3bbd0b6c624564f274c8c25aabe9ba9977daa60a4c`。本机验证日志在运行目录的 `validation/frontend-node26-20261102T233418393276Z`（Windows）和 `validation/frontend-node26-20261102T233418490839Z`（Ubuntu）。Windows 默认 Node 仍为 22.20.0。

应用内浏览器已验收 19090：首页仅有漏斗、VPA 两个策略入口，VPA 页面可嵌入加载，返回首页后 iframe 移除，无旧社区入口。只验收导航和加载，未点击扫描、采集或保存；不作为策略业务验收。未部署 35。

## 上一批验证（2026-11-02）

- Windows 与 Ubuntu：前端组件测试各 16/16、TypeScript 检查与 Vite 构建通过；仅门户/兼容入口/参数配置的 Python 测试各 28/28 通过。未运行漏斗或采集测试，未改动策略源码、参数、模型和测试。
- 从本批 Git 暂存内容导出的独立目录，在没有 QUANTAXIS 业务源码和相邻工程的情况下，按 package-lock 离线安装成功，前端 16/16、构建及门户/入口 Python 28/28 通过。原文见本次聊天工具输出；导出清单位于本机 validation/frontend-index-20261102T141651938906Z/export-manifest.json。
- Windows Node 22.20.0 的干净安装对 abbrev@5.0.0、nopt@10.0.1 出现 EBADENGINE：声明要求 ^22.22.2、^24.15.0 或 >=26.0.0。测试/构建虽通过，不能据此宣称该版本满足全部依赖声明。统一 Node 26.12.0 的 Windows 独立运行时与版本约束变更已提出，等待单独确认。
- Ubuntu 19090 首页及新 JS 资产 HTTP 200，资产 SHA256 为 396a9e37870a2f5f1eeb3bbd0b0d6c624564f274c8c25aabe9ba9977daa60a4c；公开配置 HTTP 200 且仅含 environment/label/strategies。只检查门户和资产，没有请求策略工作台或业务 API。原 Nginx PID 保持不变。
- 35 的新 Compose 配置只读校验通过，没有构建、启动或部署。Codex Chrome 不可用，应用内浏览器验收尚待用户确认，不能记录为已完成浏览器验收。
- Git 只暂存本批前端、入口、部署及对应测试；漏斗相关更改保留给负责该策略的 agent。仓库整体依赖自包含与策略链路验收不由本批局部通过替代。没有 commit、push 或部署。

## 历史记录（保留原文）

下文是此前环境准备及验收记录，其中社区入口和旧端口已退役，不作为当前启动说明。

# QUANTAXIS 策略门户

独立 Vue 3 + Element Plus + TypeScript + Vite 工程，随当前仓库在 dev 开发，单独构建为 `dist/`。正式发布仍遵循 dev 验证、确认合并 master、确认部署的流程。此工程不替代只有编译产物的旧社区客户端。

## 职责与页面

`src/main.ts` 加载并验证运行时环境配置、按需引入 Element Plus 样式；`App.vue` 提供中文 ConfigProvider、布局、菜单、首页及单 iframe 工作区；`navigation.ts` 验证配置并生成入口清单。策略页面保留在 `QUANTAXIS/QAWebServer/<strategy_id>/web/`，不迁移业务计算或数据访问。

默认显示首页，未点击入口时不创建 iframe、不请求策略。漏斗和 VPA 使用同源相对路径，由 Vite 或 Nginx 代理。社区地址来自 `/portal-config.json`：开发为本机 8080，正式为 35 的 18090。配置缺失/非法时停用入口并显示错误；生产 localhost 地址被拒绝。环境配置源在 `deploy/navigation/environments/`，区分 windows-dev、ubuntu-dev、prod；开发服务器/启动适配生成公开配置，Docker 构建注入正式公开配置，不含数据库凭据。

同一菜单重复点击不重载；切换、显式刷新会先取消旧检查，再重建唯一 iframe，未提交表单可能丢失。返回首页销毁 iframe 并取消待完成的页面检查，不自动取消后台任务。独立打开使用当前入口和新标签页。同源工作区加载前先做有 5 秒超时的 GET 检查，读取响应头后取消检查响应体；502/503、网络错误或超时显示明确错误卡片，不创建空白 iframe，刷新可重试。跨源社区页不发送此检查请求，明确显示 HTTP 状态无法核验。HTTP 成功或 iframe 加载事件均不证明业务成功，顶部标记业务状态未核验。导航本身不发起扫描、保存、采集或交易；进入子页后，其既有初始化请求仍会执行。

没有证券、行情、复权、资金、PIT 或模型计算。相关输入、单位、数据版本、准入及状态仍由各策略服务负责，不补造数据或状态。

## 开发与构建

已核对本机 Node 22.20.0、npm 11.6.4。依赖版本固定在 package.json 与 package-lock.json，运行页面使用构建资产，无 CDN 依赖。

后续主要在 Ubuntu 开发，独立目录 `/home/jinghan/workspace/QUANTAXIS`，dev 基线 `1903ee758cab018cae584984271fd5c0b9a1c01e`，origin 为 `git@github.com:jinghan99/QUANTAXIS.git`。本批未提交文件已从 Windows 有界复制到该检出；Windows 原工作区和其他改动保留。两侧分别安装 node_modules、生成 dist，不共享平台二进制，也不自动同步后续改动。Ubuntu 使用已有 nvm Node 26.12.0。

```bash
cd /home/jinghan/workspace/QUANTAXIS
source ~/.nvm/nvm.sh
npm --prefix frontend ci --no-audit --no-fund
npm --prefix frontend run dev -- --mode ubuntu-dev
npm --prefix frontend test
npm --prefix frontend run build
python3 -I -B -S -m unittest discover -s tests -p test_portal.py -v
python3 -I -B -S -m unittest discover -s tests -p test_navigation.py -v
```

验收时 Vite 已由临时用户服务 `quantaxis-portal-vite.service` 在 19091 提供，用 `systemctl --user status quantaxis-portal-vite` 和 `journalctl --user -u quantaxis-portal-vite` 查看；不要重复占用端口。该单元是 transient，未配置开机自启。Ubuntu 历史 QUANTAXIS 服务仍保留；当前 VPA 上游仍为 Windows 服务，经本次实测的 WSL mirrored localhost 访问，不能据此宣称后端迁移已完成。

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
# 访问 http://127.0.0.1:19091/，严格占用指定端口，不自动换端口
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

安装会写入 `frontend/node_modules` 与 npm 缓存；构建写入 `frontend/dist`；开发服务器写 Vite 缓存并监听 19091。独立测试在 `tests/frontend/navigation.test.ts`，用 DOM/Fetch 夹具验证导航、唯一 iframe、刷新、返回首页、未知入口、HTTP 错误、网络错误、5 秒超时、取消与切换竞态，不连接策略或数据库。构建先进行 vue-tsc 类型检查。

## 本机 Nginx 验证

见 [部署说明](../deploy/navigation/README.md)。Nginx 提供 dist 并代理现有策略服务，Vite 仅用于开发。Nginx 配置测试和启动适配测试在 `tests/test_portal.py`。API 的真实 HTTP 链路、iframe 和页面行为还需浏览器验收，单元测试不能替代。

2026-11-02 最新验证：HTTP 错误提示修正后，Windows/Ubuntu 各前端 16/16、类型检查和构建通过。此前门户 Python 配置 7/7、旧导航回归 8/8 均通过；Windows 既有启动器回归另 16/16，这些未受影响的 Python 测试没有重复运行。早期 Vitest 仓库级路径与 Nginx temp 目录问题均已修复。当前构建 JS 203.34 kB（gzip 74.67 kB）、CSS 54.59 kB（gzip 8.34 kB），初版约为 990/365 kB；大分块警告消失。Windows npm 安装仍有 nopt/abbrev 传递依赖要求更新 Node 的警告，未擅自升级 Windows Node；Ubuntu 现有 Node 26.12.0 满足要求。

19090 已经 Windows 新门户验收后交接给 Ubuntu Nginx，Chrome 显示 Ubuntu 环境标签。19091 的热更新此前用可见文字改动实测通过，当时恢复文件后 App.vue SHA256 为 `29831af3c85f1acf7b8ceeabb483bc523ec15965b415d30dc842a73b13dd9b07`，与该次改动前一致；这不是后续错误提示修正后的文件哈希。VPA iframe、刷新及社区登录页嵌入可见；独立打开已实际点击并到达统一代理下的 VPA 页面。VPA 页面/defaults 为 200，非法 API/路径 404。

错误提示批次已获确认并完成：漏斗上游 18091 不可用时，Chrome 真实显示 `HTTP 502 Bad Gateway` 错误卡片；刷新重新检查，切换到 VPA 后清除旧错误并正常加载 iframe。5 秒超时、503、网络错误及取消竞态通过上述自动化夹具验证，未将其说成真实慢服务或业务成功。修正后 Windows/Ubuntu 三个源文件逐字节一致，App.vue SHA256 为 `5cdc3e972d71c07c0b6ea82f13df67154465a5231298bc1001302af105648caa`。未启动漏斗服务、未改变 API 或数据库。

正式 profile 在本机独立 Nginx/Chrome 预检：社区指向 35:18090，未发布策略禁用，相关 API unavailable/503；测试实例已停止。35 主机 Docker Compose 2.40.3 对配置的只读校验通过，但 Docker Hub 清单请求超时，正式镜像未构建/部署，35 尚无 QUANTAXIS 目录/容器。正式策略缺 prod 适配，不能直接启用当前 dev-only 入口。

发布只读复核发现策略保存/查询过滤也固定 dev，正式适配不只是启动参数；范围证据见 `deploy/35/README.md`。35 本地缺少两种新基础镜像，既有镜像源可达但匿名 manifest 查询 401；实际 daemon 拉取尚未验证，不能把 CLI 查询失败当作全链路网络结论。

原文见本次聊天工具输出、Ubuntu `~/.local/share/quantaxis-local/navigation-nginx/logs/` 和 Vite journal；Windows 初验日志保留。项目全量业务回归、Ubuntu 后端完整迁移、正式镜像/服务与业务验收尚未完成；未提交、合并或推送。完整目标仍未完成。

忽略规则/记录批次已获单独确认：Ubuntu 新检出的 `.gitignore` 将原 `run/` 目录屏蔽改为 `/run/*`，保留 `!/run/*.py` 与 `!/run/README.md`，使新增启动脚本及说明可被 Git 发现，其他 run 文件仍被忽略。仅调整该 Ubuntu 规则并同步本文件；Windows 根忽略规则、源代码及服务均不在此次改动范围。验收检查 `git check-ignore --quiet`、`git ls-files --others --exclude-standard`、UTF-8、两侧记录一致性与 diff；不以文档检查替代业务验证。
