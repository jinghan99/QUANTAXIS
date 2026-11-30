# QUANTAXIS 代码风格总结

依据 `dev` 分支现有实现抽样（2026-11-30）。新代码优先与相邻模块保持一致；冲突时先服从 `AGENTS.md`。

## Python

### 文件与模块头

- 新模块以**中文模块 docstring** 开头，说明职责、时序约定、口径限制，而不是复述代码。示例：`QUANTAXIS/QAStrategy/chan/backtest.py:1-16`、`kernel.py:1-28`。
- 新模块第二行起使用 `from __future__ import annotations`，配合 `typing` 显式标注。示例：`backtest.py:17`。
- 旧模块保留 MIT 许可头（`setup.py`、`QUANTAXIS/__init__.py`）；新模块可省略。
- 导出用 `__all__` 显式列出公开名称。示例：`QUANTAXIS/QAStrategy/chan/__init__.py`。

### 结构

- 配置与结果优先用 `@dataclass` 承载，字段带类型与默认值；复用 `field(default_factory=...)`。示例：`backtest.py:23-41`、`kernel.py:38-65`。
- 复杂返回类型用 `Dict[str, Dict[date, object]]`、`List[Tuple[str, object]]` 等显式泛型，不省略为裸容器。
- 内部协作函数以 `_` 前缀标记（如 `_blocked_at_limit`、`_limit_ratio`）。

### 命名

- 模块/包：`lower_snake_case`；函数与变量：`snake_case`；类：`PascalCase`；常量：`UPPER_SNAKE`。
- 领域词沿用既定拼写：`qfq`、`pit`、`strategy_id`、`run_id`、`as_of`。
- 策略目录名与 `strategy_id` 一致（`chan`、`chanvpa`、`funnel`、`signals`、`trend`、`vpa`）。

### 格式

- 4 空格缩进；字符串单双引号混用，以相邻文件为准（`run/start_backend.py` 用单引号，策略层多用双引号）。
- YAPF google 基线，`.style.yapf` 启用了逗号后换行、括号前换行、逻辑运算符前换行等分裂规则；提交前不强制重排未触及文件。
- 实践行宽约 100；`chanhandler.py` 有少量超长行，属已存在风格，不据此扩大。
- 两空行分隔顶层定义，一空行分隔方法；长函数用 `# ------------------------------------------------------------------` 分隔段落。

### 导入顺序

`from __future__` → 标准库 → 第三方 → 项目内绝对导入 → 相对导入，组间空行。示例：`chanhandler.py:26-42`（stdlib → tornado → `.basehandles` → `.chan.*`）。

### 异常与错误

- 捕获具体异常（`ValueError`、`OSError`）；宽泛 `except Exception` 仅允许在重试/降级场景，并写注释 + `# noqa: BLE001`。示例：`chan/scan.py:137-143`。
- 不允许空 `except` 吞异常；保留错误链与来源上下文。
- HTTP 层用 `tornado.web.HTTPError` 表达状态；业务状态与 HTTP 状态一致。

### 分层

- Handler 只做参数解析、校验、调用服务、映射结果（`QAWebServer/chanhandler.py`）。
- 业务计算在 `QAStrategy/<strategy_id>/`，数据读取在 `QAFetch`，写入与幂等在 `QASU`，账户与撮合在 `QIFI` / `QAMarket`。
- 算法与策略不在启动脚本、Handler 或 `samples` 中堆叠。

### 测试

- 框架：`unittest`（`tests/` 下 162 个测试文件），类名 `Test*`，方法 `test_*`，中文 docstring 说明口径。
- 落点：`tests/<模块>/<strategy_id>/test_*.py`，与 `QUANTAXIS/<模块>/<strategy_id>/` 对应。
- 策略层用 `_bootstrap.py` 注入只带 `__path__` 的包壳，避免 `QUANTAXIS/__init__.py` 导入时连 MongoDB（`tests/QAStrategy/chan/_bootstrap.py`）。
- 断言具体数值与不变量（整手、T+1、涨跌停、资金非负），不只断言“不抛异常”。

## 前端（frontend/）

### 组件

- Vue 3 `<script setup lang="ts">`；props 用 `withDefaults(defineProps<{...}>(), {...})`，emits 用 `defineEmits<{ retry: [] }>()`。示例：`src/shared/components/PanelCard.vue:1-15`。
- 组件文件 `PascalCase.vue`；页面 `views/<module>/<Name>View.vue`；API 统一 `src/api/<module>/index.ts`，具名导出函数与类型。
- 共享组件集中在 `src/shared/components/`（`PanelCard`、`StatCard`、`StateBlock`、`StatusTag`、`KlineChart`），策略页不得复制。

### TypeScript

- 无分号、单引号、2 空格；显式返回类型（`Promise<T>`）；`readonly` 修饰不可变字段。示例：`src/shared/api/client.ts`。
- 所有 HTTP 走 `shared/api/client.ts` 的 `request/post/remove`，相对路径经 Vite 代理；错误统一 `ApiError`。

### UI 约定

- 文案中文；状态枚举提供中文映射；缺失值显示 `—`。
- loading / empty / error / degraded 四态显式呈现，不得把错误渲染成空表。
- 涨跌颜色由全局令牌控制：**红涨绿跌**，页面不得硬编码。
- 金额、比率、日期经 `shared/utils/format.ts`。

## 工具链

| 项 | 配置 |
|---|---|
| Python 格式 | `.style.yapf`（google 基线 + 分裂规则） |
| Lint | `.pylintrc`（仓库级，未强制 CI） |
| 前端构建 | `vue-tsc --noEmit && vite build` |
| 前端测试 | `vitest run` |
| 前端 Lint | 无 ESLint/Prettier 配置，靠构建与人工约定 |
| Node | `.nvmrc`：26.12.0（当前 NAS 为 24.15.0） |

## 不要做的事

- 不为风格统一批量重排未触及文件。
- 不新增通配导入、可变默认参数、魔法字符串。
- 不在 Handler 里写数据库访问或策略计算。
- 不用 `frontend/dist` 产物冒充源码改动。
