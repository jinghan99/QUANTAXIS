# QAAgent — 只读 AI 研究助手

## 职责

用 LangGraph 编排“模型 → 只读工具 → 模型”的研究问答，并把模型配置、运行、
消息与工具调用完整留痕。**不做**：行情采集、策略计算、写账户/持仓/订单、
下单、修改行情集合。

## 组件与入口

| 模块 | 入口 | 作用 |
| --- | --- | --- |
| `contracts.py` | `validate_security_id`、`validate_as_of`、`ToolResult` | 身份/日期/问题校验，工具结果信封 |
| `settings.py` | `normalize_settings`、`sanitize_settings` | 提供方校验、合并、密钥脱敏 |
| `provider.py` | `build_chat_model`、`probe` | OpenAI 兼容 / Ollama 客户端与连通性测试 |
| `graph.py` | `build_graph` | `agent ⇄ tools` 循环 + 预算收尾 |
| `recorder.py` | `RunRecorder` | 按发生顺序收集消息与工具调用 |
| `audit.py` | `citations_from` | 引用清单与消息序列化 |
| `service.py` | `AgentService` | 配置、健康、对话、SSE、运行查询 |
| `tools/` | `build_default_registry` | 只读工具白名单 |

HTTP：`QUANTAXIS/QAWebServer/agent/handlers.py`（`/agent/*`，含
`/agent/advice`、`/agent/advice/replay`），由
`QUANTAXIS/QAWebServer/strategies/agent.py` 的 `mount()` 挂到主后端 18089。

## 工具白名单

| 工具 | 读取集合 | 说明 |
| --- | --- | --- |
| `market_security_profile` | `stock_list`、`stock_day`、`stock_day_qfq_canonical` | 名称/市场/最新不复权收盘/前复权覆盖 |
| `market_bars` | `stock_day_qfq`（canonical 优先）、`stock_day` | as_of 之前最近 N 根日线 |
| `market_calendar` | `trading_calendar_days` | 交易日列表 |
| `strategy_trend_ranking` | `trend_daily_runs`、`trend_daily_scores` | 趋势榜最近一次结果 |
| `strategy_funnel_candidates` | `funnel_scan_runs`、`funnel_scan_candidates` | 漏斗最近一次候选 |
| `signals_recent` | `signal_messages` | 近期信号消息 |
| `system_readiness` | 主要集合计数 | 数据就绪概览 |

工具参数由 pydantic 校验，执行有超时；未注册工具、异常、超时分别返回
`failed` / `failed` / `unavailable` 信封，不会抛给模型。

## 执行逻辑

```text
POST /agent/chat
  -> 校验 question / as_of / security
  -> 读取 agent_settings，取 active 提供方（无配置 -> 503 unavailable）
  -> 创建 agent_runs（running），模型快照不含密钥
  -> LangGraph: agent(模型) -> tools(只读) -> agent ... -> finalize
  -> 落 agent_messages / agent_tool_calls，更新 agent_runs 终态
  -> 返回 answer + citations + warnings + usage
```

- `max_steps` 默认 6（1–12）；`max_tool_calls = min(max_steps×3, 24)`。
- 超时：单次模型调用用提供方 `timeout_s`，整轮预算 `timeout_s×2+30`。
- 并发：进程内最多 2 个对话。
- 状态：全部工具 `ok` → `completed`；任一 `empty/unavailable/unsupported/partial/failed`
  或预算耗尽 → `partial`；无答案 → `failed`。

## 漏斗建议卡（研究级）

`GET /agent/advice?security=SZ:301190&run_id=&refresh=0&replay=1`：

- 档位由确定性规则给出：`buy / watch / avoid`，模型不得改写；
- 入场区、失效价、目标价、风险收益比、仓位参考均来自候选已有的
  `adjusted_price_plan` 与 `technical`，缺失时降为 `watch`；
- 模型只写 2–4 句解读，按 `(security, run_id, advice_hash, model.config_version)`
  缓存；模型不可用时仍返回完整确定性卡片；
- 历史回放：扫描日次一交易日开盘入场，触及失效/目标或持有 N 日收盘退出；
  样本少于 5 条标记 `insufficient_samples`；
- 口径：前复权、研究近似，不计费用/滑点/T+1/涨跌停；不构成投资建议、不下单。

`GET /agent/advice/replay?security=...&horizon=10` 单独返回回放结果。

## 数据与口径

- 只读 `dev-qfq-canonical` 前复权；缺失时降级到每日任务快照并标记 `partial`，
  不静默换源。
- 所有查询带 `as_of` 上界；`as_of` 不能晚于今天（`Asia/Shanghai`）。
- 证券身份为 `SH/SZ/BJ:六位代码`；回答中的数字必须来自工具结果。
- 不创建交易账户、不读写 QIFI、不下单、不给买卖建议。

## 副作用

- 写 `agent_settings`、`agent_runs`、`agent_messages`、`agent_tool_calls`（仅此四个）。
- 挂载时创建索引（幂等）；不触碰行情、账户、信号集合。
- 模型调用会产生外部 API 费用；`/agent/settings/test` 也会发起一次最小调用。

## 依赖与启动

```bash
cp -a .venv .venv-agent
.venv-agent/bin/python -m pip install -r requirements-agent.txt
# 若重新克隆 .venv，请始终用 `python -m pip`，旧 bin/pip 的 shebang 仍指向 .venv
.venv-agent/bin/python run/start_backend.py --env dev --host 127.0.0.1 --port 18089 \
  --database-config /vol2/1000/docker/mongodb/client.json
```

未安装 LangGraph 时挂载仍成功，`/agent/health` 返回 `degraded`，配置页可用。

## 验证

```bash
# 纯计算 + 假模型（不连库）
.venv-agent/bin/python -m unittest discover -s tests/QAAgent -t . -v

# 追加真实 MongoDB 持久化契约（独立 environment，结束清理）
QA_AGENT_TEST_MONGO=1 MONGODB_URI=... \
  .venv-agent/bin/python -m unittest discover -s tests/QAAgent -t . -v

# 前端
npm --prefix frontend test
npm --prefix frontend run build
```

## 已知限制

- 工具只覆盖行情、趋势榜、漏斗候选、信号与就绪检查；不含缠论/VPA 深度分析。
- 不使用 LangGraph checkpointer；中断恢复靠重新提问。
- SSE 为节点级事件（工具开始/结束/答案），不是 token 级流式。
- 模型密钥以明文存于共享 MongoDB（用户确认），仅限内网可信环境。
