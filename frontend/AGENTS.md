# 前端规范（`frontend/`）

本文件约束 `frontend/` 目录。优先级：用户最新要求 > 仓库根 `AGENTS.md` > 本文件 > 现有代码风格。

## 1. 目录与后端职责对齐

一个业务域 = 一个同名目录，横跨 `views/`、`api/`、`components/`，名称必须与后端职责或策略 id 一致。

| 前端目录 | 对应后端 | 说明 |
| --- | --- | --- |
| `src/views/market/` + `src/api/market/` | `QAFetch` / `QASU` 行情集合 | 证券列表、K 线、行情总览 |
| `src/views/accounts/` + `src/api/accounts/` | `QIFI` / `QAMarket` | 账户、资金曲线、成交、持仓 |
| `src/views/collection/` + `src/api/collection/` | `QASU` 采集任务 | 任务、逐证券回执 |
| `src/views/system/` + `src/api/system/` | `QAWebServer` / `QASetting` | 就绪、调度、环境 |
| `src/views/cockpit/` | 聚合视图 | 只组合其它模块的公开 API，不新建数据访问 |
| `src/views/strategies/<strategy_id>/` + `src/api/strategies/<strategy_id>/` | `QAStrategy/<strategy_id>` 及 `QAWebServer/<strategy_id>` | 策略页面；`strategy_id` 必须与后端一致 |
| `src/components/<module>/` | 上述模块 | 模块私有组件 |
| `src/shared/` | `QAUtil` | 跨模块共享：API 客户端、通用组件、composables、格式化 |
| `src/app/` | 启动装配层 | 外壳、路由、运行时配置；不承载业务逻辑 |

规则：

- **一个后端进程承载全部策略**：策略的 HTTP 适配器由 `QUANTAXIS/QAWebServer/strategies/<strategy_id>.py` 的 `mount(database)` 注册到主后端 18089，禁止为单个策略新增端口或守护进程。新增策略时同步新增该 mount 模块与前端目录。
- 开发环境只保留两个端口：前端 19091 + 后端 18089；生产由 Nginx 代理前端静态资源与后端路径。
- 新增页面先落 `views/<module>/`，其 API 必须落 `api/<module>/index.ts`，禁止在组件里直接写 `fetch`。
- 策略页面只能放在 `views/strategies/<strategy_id>/`；不得把策略页面放进通用 `views/`，也不得为策略复制共享组件。
- `src/shared/` 只放真正跨模块的能力；当只有一处使用时，放回该模块。
- 视图可以依赖 `shared/` 和 `app/`（配置、导航）；不得直接引用另一个业务模块的组件。跨模块数据通过该模块的 `api/` 公开函数获取。
- 每个模块或策略目录必须有 `README.md`：职责、入口、数据来源、错误/空态、验证命令、已知限制。
- 组件命名 `PascalCase.vue`；页面命名 `<Module>View.vue` 或 `<Strategy>View.vue`；API 文件统一 `index.ts`，导出具名函数与类型。
- 删除或移动模块时同步更新 `router.ts`、`navigation.ts`、测试与 README，不留失效引用。

## 2. 数据与状态

- 所有 HTTP 调用经 `src/shared/api/client.ts`；错误统一抛 `ApiError`，界面用 `errorMessage()` 展示。
- 加载/空/错误必须三态分离，复用 `StatCard` / `PanelCard` / `StateBlock` / `StatusTag`，不得把错误渲染成空表或默认值。
- 缺失值显示 `—`；`unavailable` / `partial` / `unsupported` 必须原样可见。
- K 线默认 **前复权**（`adjust=qfq`）。快照未覆盖时必须展示 `coverage=partial` 与覆盖区间，禁止静默切换为不复权。
- A 股语义：**红涨绿跌**（`--color-up` 为红、`--color-down` 为绿），由全局令牌统一控制，页面不得硬编码涨跌色。
- 金额、比率、日期必须经 `shared/utils/format.ts`；等宽数字统一 `.mono` / `.metric`。
- 批量请求不得由前端展开服务端已知的全集。例如“全部已采集证券”只发送 `scope: 'all'`，由后端在已采集范围与权限内解析；只有用户逐项选择时才发送 `scope: 'specified'` 与显式列表，前端不得先拉取全市场再塞进请求体。
- 证券代码统一使用 `shared/components/SecurityTag.vue`，且**只要出现证券代码就必须同时显示证券名称**：组件显示代码 + 名称、名称自动查询并缓存、点击进入行情/漏斗详情，悬停时弹出简介（市场、已采集行业、最新收盘/涨跌幅、前复权覆盖、清单来源）。不得在页面里重复拼代码与名称，不得只显示裸代码；名称/行业/行情/快照缺失时显示“名称未采集”“未采集”或 `—`，不得伪造。简介只读取本地已采集集合，不接外部实时行情。

## 2.1 中文语境与文案

- 界面文案、按钮、标题、空态、错误、状态和操作提示优先使用中文语境词汇，避免直接暴露英文枚举或内部代码。
- 状态、信号、组件、任务阶段等必须提供中文展示映射，例如 `BUY/WATCH/SKIP` 显示为“买入/观察/跳过”，`stored/available/unavailable` 显示为“已存储/可用/不可用”。
- **策略页面固定四区块**：每个策略详情页必须包含“今日事件提醒、事件明细、单股资金回测、后续涨跌概率（1/3/5/10/20 日）”。优先复用 `shared/components/` 的 `PanelCard`、`StatCard`、`StatusTag`、`LineChart` 与 `SecurityTag`；概率必须展示样本量、基准/条件口径与验证状态，样本不足或接口失败时显式显示 `unavailable`/原因，不得渲染成正常空表或伪造概率。
- 英文仅用于代码、接口字段、模型/算法名、日志原文和不可翻译的专有名词；需要保留技术标识时，使用“中文名称 + 小号等宽原文”并列展示。
- 新增页面或组件时，检查浏览器中是否仍有裸露英文状态；接口原值可保留在 `title`、代码块或辅助信息中，不得作为主要界面文案。
- 中文文案应准确表达业务语义，不使用“成功”“正常”等模糊词掩盖 `partial`、`unavailable`、`unsupported`、`degraded` 等真实状态。

## 3. 样式与响应式

- 颜色、间距、圆角、字体只使用 `src/app/styles/tokens.css` 的令牌；全局布局类在 `global.css`。
- 页面主体使用卡片布局，详情使用抽屉（`el-drawer`）；左导航在 `app/components/SideNav.vue`。
- 断点：`1200px` 收为两列，`860px` 单列，`900px` 以下侧栏收为抽屉；所有表格外层必须有 `.scroll-x`。
- 不允许页内一次性样式覆盖全局令牌；模块样式使用 `<style scoped>`。

## 4. 验证

```bash
npm --prefix frontend test        # Vitest，测试位于 tests/frontend/
npm --prefix frontend run build   # vue-tsc + Vite 构建
```

- 新增组件/工具/API 映射必须有测试；纯展示改动至少覆盖状态分支。
- 每次前端改动交付前必须完成根 `AGENTS.md` 第 9.0 节的三件套：
  1. **接口测试**：真实请求 `127.0.0.1:19091`（经 Vite 代理）与 `127.0.0.1:18089`（直连），核对状态码与字段；
  2. **浏览器测试**：用 Playwright MCP（`playwright_*`）操作受影响页面，核对文案/DOM、网络请求、console 无 error，截图存 `.local/evidence/`；
  3. **CPU 验收**：`.venv/bin/python run/check_cpu.py --seconds 10 --watch-quantaxis` 退出码为 0。
  三项的命令与原文输出须写进交付说明，缺一按未完成处理。
- 浏览器验收记录实际路由、接口返回与截图；不以构建通过替代业务验证。
- 依赖变更必须更新 `package-lock.json`；Node 版本以 `package.json` 的 `engines` 为准。
