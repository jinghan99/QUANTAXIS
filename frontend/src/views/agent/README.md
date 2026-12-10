# views/agent — AI 研究助手

## 职责

- `AgentView.vue`：只读研究问答。展示模型健康状态、工具调用进度、回答、引用
  与最近运行；模型未配置时引导到 `/system/agent`。
- 页面只调用 `src/api/agent/index.ts`，不直接访问数据库或拼接后端地址。

## 数据来源

| 接口 | 用途 |
| --- | --- |
| `GET /agent/health` | 判断是否已配置可用模型 |
| `POST /agent/stream` | SSE：工具开始/结束 + 最终答案（失败时回退 `POST /agent/chat`） |
| `GET /agent/runs` | 最近运行 |
| `GET /agent/run?run_id=` | 运行详情（消息 + 工具调用） |

## 状态

- 加载：健康检查与运行列表分别显示加载态。
- 空：无提问、无运行记录。
- 错误：健康检查失败、SSE 失败且回退失败，均显示中文错误，不渲染为空表。
- 降级：答案状态 `partial` 时显示对应标签与 warnings。

## 已知限制

- 不渲染 Markdown，回答按纯文本展示。
- 引用只展示工具、as_of 与状态，不内嵌原始行情表。
- 流式仅节点级事件，不是 token 级。
