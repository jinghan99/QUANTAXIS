# 当前门户部署约定（2026-11-02）

门户源码统一在本仓库 `frontend/`。fnOS 开发服务使用 Vite 19091，Nginx 19090 服务 `frontend/dist/` 并代理既有策略路径。配置源是本目录的两个 environments JSON（`fnos-dev`、`prod`）；公开配置不再包含旧社区地址。运行配置写入本机运行目录，不是额外源码工程。

先从仓库根目录执行 `npm --prefix frontend ci`、`npm --prefix frontend test`、`npm --prefix frontend run build`。然后用 `python run/start_portal.py --profile fnos-dev --nginx <path> --mime-types <path>` 启动专用 Nginx。已有 Nginx 实例不得重复启动。旧 start_frontend/start_navigation 与 local-dev 前端脚本仅转交同一门户入口，不再服务旧 HTML 客户端。

本批只变更前端及配置，不启停业务后端、不执行策略，不部署 35。真实端口、代理状态和浏览器验收须单独记录。

## 本批验证（2026-11-02）

- Windows 与 Ubuntu：前端组件测试各 16/16、TypeScript 检查与 Vite 构建通过；仅门户/兼容入口/参数配置的 Python 测试各 28/28 通过。未运行漏斗或采集测试，未改动策略源码、参数、模型和测试。
- 从本批 Git 暂存内容导出的独立目录，在没有 QUANTAXIS 业务源码和相邻工程的情况下，按 package-lock 离线安装成功，前端 16/16、构建及门户/入口 Python 28/28 通过。原文见本次聊天工具输出；导出清单位于本机 validation/frontend-index-20261102T141651938906Z/export-manifest.json。
- Windows Node 22.20.0 的干净安装对 abbrev@5.0.0、nopt@10.0.1 出现 EBADENGINE：声明要求 ^22.22.2、^24.15.0 或 >=26.0.0。测试/构建虽通过，不能据此宣称该版本满足全部依赖声明。统一 Node 26.12.0 的 Windows 独立运行时与版本约束变更已提出，等待单独确认。
- Ubuntu 19090 首页及新 JS 资产 HTTP 200，资产 SHA256 为 396a9e37870a2f5f1eeb3bbd0b0d6c624564f274c8c25aabe9ba9977daa60a4c；公开配置 HTTP 200 且仅含 environment/label/strategies。只检查门户和资产，没有请求策略工作台或业务 API。原 Nginx PID 保持不变。
- 35 的新 Compose 配置只读校验通过，没有构建、启动或部署。Codex Chrome 不可用，应用内浏览器验收尚待用户确认，不能记录为已完成浏览器验收。
- Git 只暂存本批前端、入口、部署及对应测试；漏斗相关更改保留给负责该策略的 agent。仓库整体依赖自包含与策略链路验收不由本批局部通过替代。没有 commit、push 或部署。

## 历史记录（保留原文）

下文包含已退役的社区入口和此前验收状态，不作为当前操作说明。

# 本机策略门户 Nginx

本目录管理 Windows/Ubuntu 开发门户与三环境配置源。35 的独立门户镜像/Compose 配置在 `deploy/35/`，尚未实际部署。默认入口 `127.0.0.1:19090`，保留原社区与策略服务；当前门户主运行环境为 Ubuntu。

## 资产与代理契约

`nginx.conf.template` 由 `run/start_portal.py` 用真实 dist、mime.types、端口渲染，配置写入 `%LOCALAPPDATA%/quantaxis-local/navigation-nginx/conf/nginx.conf`，日志写入同目录 `logs/`。不读取数据库连接文件或 QUANTAXIS 包。

| 路径 | 上游或资源 |
| --- | --- |
| `/`、`/index.html`、构建资产 | `frontend/dist/` |
| `/strategies/funnel` 及其子路径 | `http://127.0.0.1:18091`，保留 URI |
| `/strategies/vpa` 及其子路径 | `http://127.0.0.1:18092`，保留 URI |
| `/vpa/api/` | `http://127.0.0.1:18092`，保留 URI |
| `/dragon/api/` | `http://127.0.0.1:18089`，保留 URI |

请求方法、正文、查询参数及 HTTP 错误状态保持原语义；API 不改写为 SPA 首页、不自动重试。连接超时 5 秒，收发读写间隔超时 60 秒，正文上限 2 MiB（沿用 VPA 服务总上限；接口仍执行自身更严格校验）。这些超时不代表策略任务会被取消。无关路径返回 404。

社区继续使用其 8080 原入口，不在此处增加 `/community/` 前缀或改变其 API 代理。策略页内相对 API 请求经同一 Nginx 转发。策略的持久化、取消和执行语义不由门户改变。

## 便携 Nginx 与启动

本批使用官网 Windows 便携版 1.31.8，保存到 `%LOCALAPPDATA%/quantaxis-local/tools/nginx-1.31.8/`，不注册系统服务、不修改全局 PATH；压缩包保留在 tools 下。下载地址 `https://nginx.org/download/nginx-1.31.8.zip`。Windows Nginx 用于本机验证，不据此证明 Linux/35 容器部署能力。

先完成前端构建。以下检查会创建专属运行目录、写入配置及 Nginx 检查日志，但不绑定端口：

检查使用独立的 `conf/nginx-check.conf` 和 `logs/nginx-check.pid`，与实际启动的 `conf/nginx.conf`、`logs/nginx.pid` 分开，避免 Nginx 配置检查产生的 PID 文件影响实例识别。

```powershell
$portalNginx = Join-Path $env:LOCALAPPDATA 'quantaxis-local/tools/nginx-1.31.8/nginx.exe'
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -I -B -S run/start_portal.py --nginx $portalNginx --check
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -I -B -S -m unittest discover -s tests -p test_portal.py -v
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -I -B -S -m unittest discover -s tests -p test_navigation.py -v
```

完成检查、获得本批切换授权后，先核对 19090 的 PID、可执行文件和完整命令确为旧 `run/start_navigation.py`，仅停止这一进程，再启动门户；启动脚本不自动杀进程：

```powershell
& C:/Users/jinghan/miniconda3/envs/quantaxis/python.exe -I -B -S run/start_portal.py --nginx $portalNginx
```

`--runtime` 可指定隔离运行目录，`--port` 可指定验证端口；现有 PID 文件出现时拒绝覆盖配置，须先核实既有进程，不根据文件年龄删除 PID。脚本显示 launch requested 只是启动请求，需核对实际监听 PID、首页/资产/代理响应及 Chrome 页面。

## 验收与回退

验证首页按需加载、三个入口、刷新与独立打开、返回首页、Vite 热更新；真实 GET 核对策略页面、VPA defaults 和静态资产，非法路径/API 检查真实错误。不要为验证门户而点击扫描、保存或下单。Nginx `access.log`、`error.log`、`launcher.log` 保留原文。全套业务回归、社区登录后能力与生产部署另行验证。

回退前检查专属 `logs/nginx.pid` 对应进程和命令。使用相同的可执行文件、prefix 和配置对该实例执行 `-s quit`，确认它释放 19090，然后用原 `run/start_navigation.py` 恢复旧导航。保留日志、构建资产和原有未提交改动；不停止其他策略服务，不删除数据或 PID 证据。

2026-11-02 Windows 工件：官网便携版 1.31.8；压缩包 SHA256 `FBB1501009BE34655CC238D460714CF20391B639013F4C73859813D7938783FD`（本地摘要，不等同发布方签名）。初验 temp 父目录缺失问题已修复，完整 nginx -t 通过，Windows 19090 曾实际提供新门户；此后仅停止本批 Windows Nginx，交接 Ubuntu，其他 Windows 服务保留。

Ubuntu 使用现有 APT 元数据下载 nginx/nginx-common `1.24.0-2ubuntu7.19`，仅 dpkg-deb 提取至 `~/.local/share/quantaxis-local/tools/ubuntu-nginx/extracted/`，未执行安装脚本或注册系统 Nginx 服务。动态依赖及 nginx -t 已核验。

```bash
cd /vol2/1000/fn/workspace/QUANTAXIS
python3 -I -B -S run/start_portal.py --profile fnos-dev \
  --nginx ~/.local/share/quantaxis-local/tools/ubuntu-nginx/extracted/usr/sbin/nginx \
  --mime-types ~/.local/share/quantaxis-local/tools/ubuntu-nginx/extracted/etc/nginx/mime.types --check
# 当前 19090 已在运行，不要再次启动；首次启动在释放端口并核对实例后去掉 --check。
```

实际运行目录为 `~/.local/share/quantaxis-local/navigation-nginx/`，含独立 conf/logs/temp 和公开 portal-config.json。环境选择使用 `--profile fnos-dev|prod`，未配置的策略上游生成 unavailable/503，不回退开发服务。重复检查运行中实例会因 PID 保护拒绝覆盖配置，这是保护行为；另用独立 `--runtime` 做配置检查。

最新验证与问题清单见 `frontend/README.md`。Ubuntu 19090、Vite 19091、热更新与浏览器切换已核验；漏斗上游 18091 不可用，错误显示改善待确认。临时 19093/19094 预检实例已按所属 PID 退出，日志保留。未部署 35、未提交代码。
