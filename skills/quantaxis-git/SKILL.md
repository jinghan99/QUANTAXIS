---
name: quantaxis-git
description: 当需要为 QUANTAXIS 提交代码、推送分支、同步上游或走 master 合并/发布流程时使用；包含 SSH 部署密钥、/usr/bin/git、dev 基线、codex/ 分支前缀与 push 前后核对。
whenToUse: 用户要求 commit、push、合并、同步 upstream 或发布时；不用于代码编写（quantaxis-dev / quantaxis-strategy）。
---

# QUANTAXIS Git 交付

## 环境

- 仓库：`/vol2/1000/fn/workspace/QUANTAXIS`；origin `git@github.com:jinghan99/QUANTAXIS.git`；upstream `https://github.com/yutiansut/QUANTAXIS.git`。
- 认证：ed25519 部署密钥（仅本仓库、写权限），仓库级 `core.sshCommand` 指向 `/vol2/1000/fn/workspace/.git-keys/id_ed25519_quanta` 与独立 `known_hosts`。私钥不提交、不打印、不外移。
- fnOS 自带 `/usr/local/bin/git` 2.43 的 exec-path 损坏（https 报 `remote-https is not a git command`）；远程操作使用 `/usr/bin/git` 或 `GIT_EXEC_PATH=/var/apps/git/target/libexec/git-core`。SSH push 不受影响。
- 克隆镜像仅用于首次拉取，不得留在 `.git/config`。

## 分支与授权

- 基线 `dev`；功能与修复用 `codex/<topic>` 分支，验证后并入 `dev`。
- `master` 只在生产发布时由 `dev` 合并；合并前说明范围、测试结果与剩余问题并获确认。
- commit 与 push 按批授权；只授权部分文件时不得捎带业务、依赖、配置或样本。
- 原有未提交改动归用户所有：不 reset、不自动 stash、不强推。

## 流程

```bash
/usr/bin/git fetch origin            # 先确认无分叉
/usr/bin/git status --porcelain      # 只 stage 本批文件
/usr/bin/git add <files>
/usr/bin/git commit -m "<type>: <描述>"
/usr/bin/git push origin <branch>
/usr/bin/git ls-remote --heads origin <branch>   # 核对远端 SHA
```

- 提交信息沿用仓库风格：`feat:` / `fix:` / `docs:` / `chore:` + 中文描述。
- push 后核对本地与远端 SHA 一致；失败保留原文并按证据口径报告。
- 生产部署（35 拉取 master）另行确认；push 不等于已部署。

## 规则全文

仓库 `AGENTS.md` 第 10 节。
