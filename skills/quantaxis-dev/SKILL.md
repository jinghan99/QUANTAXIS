---
name: quantaxis-dev
description: 当需要在 fnOS NAS 上启动、调试、测试或构建 QUANTAXIS 时使用（后端 18089、前端 19091、MongoDB 192.168.1.35、import 连接数据库的已知副作用）。
whenToUse: 用户要求启动/重启服务、跑测试、安装依赖、排查环境或构建前端时；不用于策略规则设计（quantaxis-strategy）与提交推送（quantaxis-git）。
---

# QUANTAXIS 环境与运行

## 当前事实（2026-11-30）

| 项 | 值 |
|---|---|
| 唯一开发副本 | `/vol2/1000/fn/workspace/QUANTAXIS`（fnOS NAS，Linux） |
| Python | 3.11.2（系统解释器；项目依赖未安装、无 venv） |
| Node / pnpm | v24.15.0 / 11.7.0 |
| MongoDB | `192.168.1.35:27017`（本机即 35），库 `quantaxis`；dev/prod 共用 |
| docker | CLI 无 socket 权限，不得以容器内操作替代宿主机验证 |

## 硬约束

- 命令一律在 NAS 的 Bash 执行；禁 Windows/WSL/PowerShell/`.exe`，禁读写 `/mnt/c`、`/mnt/e`。
- `import QUANTAXIS` 可能连接 MongoDB 并建索引：导入、CLI、烟测前先说明副作用并获确认。
- 安装依赖、建 venv、启停服务、跑会落库的测试都属于写入，先报告后执行。
- 不另起第二份 MongoDB，不退化为 SQLite、内存数据或其它数据库。

## 启动（依赖就绪并获授权后）

```bash
# 后端 dev：127.0.0.1:18089
python3 run/start_backend.py --env dev --host 127.0.0.1 --port 18089
# 前端 dev：0.0.0.0:19091，Vite 代理到 18089
cd frontend && npm run dev
```

依赖安装（先获确认）：

```bash
python3 -m pip install -r requirements.txt
# 或按锁定版本
python3 -m pip install -r local-dev/requirements.lock
```

## 测试与构建

```bash
# Python：unittest，tests/ 下按模块与策略分组
python3 -m unittest discover -s tests -t .
# 前端
cd frontend && npm run build   # vue-tsc --noEmit + vite build
cd frontend && npm test        # vitest run
```

测试可能连共享 MongoDB；只跑静态或纯函数测试前先确认无落库副作用。

## 验收口径

- 启动成功不等于业务成功：核对真实 HTTP 链路、数据读回与日志原文。
- 页面改动另需浏览器验收（Playwright），构建与单测不能替代。
- 失败如实记录 `failed` / `partial` / `unavailable`，不得伪造成功或展示为正常空表。

## 相关文档

- 规则：仓库 `AGENTS.md`（2.1 环境、2.2 基线、8.1 前端、9 测试）
- 代码风格：同目录 `references/code-style.md`
- 入口：`run/start_backend.py`、`run/start_frontend.py`、`local-dev/run_backend.py`
