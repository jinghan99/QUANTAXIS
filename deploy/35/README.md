# 35 部署：当前方案（2026-11-02）

本批只整理部署草案，未执行部署。

- 正式来源仅为 Fork 的 master；目标目录 `/vol2/1000/docker/quantaxis`。
- Compose 仅保留后端 backend（18089）及新 Vue 门户 portal（19090）。旧社区 frontend 服务、18090 端口、frontend-source.json 和额外仓库下载步骤已移除。
- portal 使用本仓库 `frontend/Dockerfile`、package.json/package-lock.json 和三环境配置；构建镜像 Node 26.12.0-bookworm-slim，运行镜像 Nginx 1.31.8-alpine。后端 Dockerfile 使用本仓库 Python 依赖锁。
- MongoDB 继续为既有共享服务器，认证文件通过原部署配置只读挂载。此批没有数据库、模型、调度或策略规则改动。
- 构建、启动、真实 HTTP/浏览器和业务验收仍是部署后的独立步骤；配置校验不能证明已部署。

确认 master 发布及部署授权后，使用本目录 `.env.example` 和 `bash deploy/35/deploy.sh --check` 审阅守卫。实际部署命令会构建并启动 backend、portal，须另行授权；本批未运行。

## 本批验证（2026-11-02）

- Windows 与 Ubuntu：前端组件测试各 16/16、TypeScript 检查与 Vite 构建通过；仅门户/兼容入口/参数配置的 Python 测试各 28/28 通过。未运行漏斗或采集测试，未改动策略源码、参数、模型和测试。
- 从本批 Git 暂存内容导出的独立目录，在没有 QUANTAXIS 业务源码和相邻工程的情况下，按 package-lock 离线安装成功，前端 16/16、构建及门户/入口 Python 28/28 通过。原文见本次聊天工具输出；导出清单位于本机 validation/frontend-index-20261102T141651938906Z/export-manifest.json。
- Windows Node 22.20.0 的干净安装对 abbrev@5.0.0、nopt@10.0.1 出现 EBADENGINE：声明要求 ^22.22.2、^24.15.0 或 >=26.0.0。测试/构建虽通过，不能据此宣称该版本满足全部依赖声明。统一 Node 26.12.0 的 Windows 独立运行时与版本约束变更已提出，等待单独确认。
- Ubuntu 19090 首页及新 JS 资产 HTTP 200，资产 SHA256 为 396a9e37870a2f5f1eeb3bbd0b0d6c624564f274c8c25aabe9ba9977daa60a4c；公开配置 HTTP 200 且仅含 environment/label/strategies。只检查门户和资产，没有请求策略工作台或业务 API。原 Nginx PID 保持不变。
- 35 的新 Compose 配置只读校验通过，没有构建、启动或部署。Codex Chrome 不可用，应用内浏览器验收尚待用户确认，不能记录为已完成浏览器验收。
- Git 只暂存本批前端、入口、部署及对应测试；漏斗相关更改保留给负责该策略的 agent。仓库整体依赖自包含与策略链路验收不由本批局部通过替代。没有 commit、push 或部署。

## 历史记录（保留原文）

下文是此前部署设计和预检证据。其旧社区克隆、frontend 服务、18090 与三容器描述已经退役，不作为当前部署说明。

# 35 正式环境部署

本目录是部署准备文件，不表示已经部署。正式源代码只能来自 Fork 的 `master`。开发、测试和修复在 `dev` 中完成，确认合并到 `master` 并推送后，再由用户确认生产部署。

## 目标布局

- 主机：`192.168.1.35`。
- 项目目录：`/vol2/1000/docker/quantaxis`。
- 后端：`http://192.168.1.35:18089`；原社区：`http://192.168.1.35:18090`；统一门户：`http://192.168.1.35:19090`。
- 容器：`quantaxis-prod-backend`、`quantaxis-prod-frontend`、`quantaxis-prod-portal`。
- 共用 MongoDB：`192.168.1.35:27017/quantaxis`，不启动新 MongoDB，不修改现有 MongoDB Compose。
- 应用连接文件：`/vol2/1000/docker/mongodb/client.json`，只读挂载到后端。该文件须允许容器 UID 1000 读取；前端不挂载凭据。

## 首次部署（本批未执行）

门户独立使用 `frontend/Dockerfile`（Node 26.12.0 构建、Nginx 1.31.8-alpine 运行），镜像标签同 master 提交号；部署脚本额外检查两种基础镜像并构建 portal。构建上下文排除 node_modules/dist。公开配置来自 prod.json，社区地址不使用访问者 localhost。现有漏斗/VPA 是 dev-only 研究服务，未加入正式 Compose；门户相应入口禁用、API 返回 unavailable/503。正式策略适配和业务准入须另批完成。

2026-11-02 只读核验：35 Docker Compose 2.40.3，配置校验通过；当时没有 QUANTAXIS 目录/容器。Docker Hub manifest 请求超时，两种新基础镜像尚未验证可拉取，完整镜像构建、健康检查、正式代理与浏览器验收均未进行。未绕过 master 守卫部署当前 dev。前端 Windows/Ubuntu 测试与预检证据见 `frontend/README.md`，不能替代正式部署验收。

补充预检：使用 35 既有 7890 代理仅对 manifest 客户端重试（未改 Docker daemon 配置），仍在 Docker CDN 下载处 EOF。容器用 portal.nginx.conf 在 Ubuntu 非 root 宿主的解析阶段为 syntax ok，但完整 -t 受宿主 80 端口权限限制，不能替代真实容器验证。无镜像构建或容器发布成功证据，不应记录为已部署。

2026-11-02 15:06 后的只读复核：35 仍没有 QUANTAXIS 容器/检出；Docker daemon 本地不存在 `node:26.12.0-bookworm-slim`、`nginx:1.31.8-alpine`。daemon 已配置 `docker.fnnas.com` 镜像源，该源对两种镜像的匿名 manifest 请求返回 HTTP 401，说明源可达但匿名查询未获准；此前 Docker CLI 直连/代理查询的失败不能单独证明 daemon 通过既有镜像源必然无法拉取。实际 pull 和完整构建仍未验证，未修改镜像源或登录配置。

正式策略适配的实际边界：`QUANTAXIS/QAWebServer/strategies/funnel.py` 在主后端挂载时调用索引初始化；`QASU/funnel/repository.py:42-72` 的读取/更新过滤和候选保存、`QASU/vpa/repository.py:60-149` 的运行/证据/结果操作均固定 dev；`QAStrategy/funnel/tasks.py:76` 与 `QAStrategy/vpa/service.py:198-299` 同样固定 dev。它们不能靠新增 CLI prod 标签获得环境隔离，需要单独报告持久化、上下文与证据契约的适配范围并验证。当前正式门户继续明确停用这些策略入口。

发布脚本的 `compose up` 会启动本 Compose 中所有服务，并非仅发布门户；正式执行前须确认后端、社区和门户的整体启动及副作用范围。当前 dev 相比本地 master 还包含既有规则、漏斗、VPA 三个提交，本批门户文件未提交，尚无可发布的已验收 master 版本；不得从此状态直接部署。

确认代码已合并到 `master`，在 35 的 SSH 终端执行：

```bash
git clone --branch master --single-branch https://github.com/jinghan99/QUANTAXIS.git /vol2/1000/docker/quantaxis
cd /vol2/1000/docker/quantaxis
cp deploy/35/.env.example deploy/35/.env
# 审阅 .env 中的地址、端口和 MongoDB 连接文件路径
bash deploy/35/deploy.sh --check
bash deploy/35/deploy.sh
```

执行账号需有该目录权限和 Docker 权限；沿用服务器现有 `sudo docker` 管理方式时，可在确认后以对应权限运行部署脚本。宿主机需要 Git、Bash、Python 3、Docker Compose v2，并预先准备 `python:3.11-slim` 基础镜像。

脚本验证 master、干净工作区、Fork origin、35 主机 IP 和目标目录。只执行 `git pull --ff-only origin master`，不会切分支、reset、stash、强推或清理数据卷。拒绝检查后不能绕过守卫直接部署 dev。

前端从 `frontend-source.json` 指定仓库获取，并固定到记录的提交；暂存目录 `.frontend/` 不入 Git，但进入镜像构建。CDN 依赖在构建镜像时准备，运行页面使用镜像内资源。构建需要访问 Python/系统包源及 CDN，首次生产构建仍需实测。

两个服务共用按 master 提交号命名的镜像。后端监听容器内 `18089`，前端监听 `18090`，通过 Docker 服务名 `backend` 转发 API。生产关闭 debug/autoreload，调度使用 `jobs_prod`，不会自动开始采集或选股。

## 验证与证据

```bash
cd /vol2/1000/docker/quantaxis
export QUANTAXIS_IMAGE_TAG="$(git rev-parse --short=12 HEAD)"
docker compose --env-file deploy/35/.env -f deploy/35/compose.yaml ps
curl --fail http://192.168.1.35:18089/readiness
curl --fail http://192.168.1.35:18090/api/readiness
```

核对 `environment=prod`、`debug=false`、`autoreload=false`、MongoDB 地址和数据库名、实际数据行数。容器健康或空库的 ready 不代表行情采集和策略已经完成。页面的账户、行情等功能以真实数据和后端支持范围为准。

部署日志和容器状态保存在 `.receipts/`；保留原文。重启策略 `unless-stopped`，日志轮转每文件 20MB、保留 3 份。脚本不自动删除旧镜像或数据，回退须明确选择已验证的旧 master 镜像/版本后另行确认。

本次仅完成文件及本地验证时，应将 Docker 构建、35 启动、真实页面访问与业务数据验收标记为待部署验证。
