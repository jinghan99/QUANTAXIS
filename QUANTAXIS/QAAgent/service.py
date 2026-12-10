"""Agent 服务：配置、连通性、对话编排与审计落库。

服务只在 Handler 中异步调用；工具读取走线程池，模型调用走 async。
一次对话最多写 ``agent_runs`` / ``agent_messages`` / ``agent_tool_calls``
三条链路，行情与账户集合保持只读。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any
from uuid import uuid4

from .audit import citations_from, text_of
from .contracts import (AgentProviderError, AgentUnavailable,
                        AgentValidationError, ToolContext, now_iso,
                        summarize_run_status, validate_as_of, validate_question,
                        validate_run_id, validate_security_id)
from .provider import build_chat_model, probe
from .recorder import RunRecorder
from .settings import (active_provider, normalize_settings, provider_snapshot,
                       sanitize_settings)

LOGGER = logging.getLogger(__name__)

ADVICE_PROMPT = """你是 QUANTAXIS 漏斗策略的研究助手。下面 JSON 是系统按固定规则算出的研究级建议卡，数字不可修改。
请用 2–4 句简体中文说明：结论、关键依据、主要风险。要求：
1. 不得修改、重算或新增任何价格、比例、日期或分数；
2. 不得给出下单、加仓或减仓指令，不得承诺收益；
3. 必须提到数据缺口（扫描状态、新闻未接入）；
4. 不要重复整张卡片，不要输出免责声明。"""


def _usage(messages: list[Any]) -> dict[str, int]:
    total = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    for message in messages or []:
        metadata = getattr(message, "usage_metadata", None) or {}
        for key in total:
            try:
                total[key] += int(metadata.get(key) or 0)
            except (TypeError, ValueError):
                continue
    return total


class AgentService:
    def __init__(self, repository: Any, environment: str = "dev",
                 registry: Any = None, concurrency: int = 2):
        self.repository = repository
        self.environment = environment
        if registry is None:
            try:
                from .tools import build_default_registry
                registry = build_default_registry()
            except ImportError as exc:  # 基础环境未安装 agent 依赖时仍可提供配置页
                LOGGER.warning("Agent tools unavailable: %s", exc)
                registry = None
        self.registry = registry
        self._semaphore = asyncio.Semaphore(max(1, int(concurrency)))
        self._closed = False

    # ------------------------------------------------------------------ config
    def health(self) -> dict[str, Any]:
        engine = self._engine_status()
        try:
            document = self.repository.settings()
        except Exception as exc:  # noqa: BLE001 - 健康检查不抛异常
            return {"status": "unavailable", "engine": engine,
                    "error": type(exc).__name__}
        try:
            provider_id, provider = active_provider(document)
        except AgentUnavailable as exc:
            return {"status": "unavailable", "engine": engine, "error": str(exc)}
        return {
            "status": "available" if engine == "ready" else "degraded",
            "engine": engine,
            "provider_id": provider_id,
            "label": provider.get("label") or provider_id,
            "type": provider.get("type"),
            "model": provider.get("model"),
            "config_version": int((document or {}).get("config_version") or 0),
            "error": None if engine == "ready" else "未安装 langgraph/langchain-openai",
        }

    @staticmethod
    def _engine_status() -> str:
        try:
            import langgraph  # noqa: F401
            import langchain_openai  # noqa: F401
        except ImportError:
            return "missing"
        return "ready"

    def public_settings(self) -> dict[str, Any]:
        return sanitize_settings(self.repository.settings())

    def save_settings(self, payload: Any, *, updated_by: str = "user") -> dict[str, Any]:
        existing = self.repository.settings()
        normalized = normalize_settings(payload, existing)
        saved = self.repository.save_settings(normalized, updated_by=updated_by)
        return sanitize_settings(saved)

    async def test_connection(self, provider_id: str | None = None) -> dict[str, Any]:
        document = self.repository.settings()
        if provider_id:
            provider = (document or {}).get("providers", {}).get(provider_id)
            if not provider:
                raise AgentValidationError("提供方不存在")
        else:
            _, provider = active_provider(document)
        model_timeout = float(provider.get("timeout_s") or 60)
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(probe, provider),
                timeout=min(model_timeout + 5, 40))
        except asyncio.TimeoutError:
            return {"status": "failed", "error": "连通性测试超时"}
        except AgentProviderError as exc:
            return {"status": "failed", "error": str(exc)}

    # -------------------------------------------------------------------- chat
    async def chat(self, question: Any, as_of: Any = None, security: Any = None,
                   sink: Any = None) -> dict[str, Any]:
        if self._closed:
            raise AgentUnavailable("Agent 服务已关闭")
        if self.registry is None:
            raise AgentUnavailable(
                "未安装 AI 依赖，请使用 .venv-agent 启动后端并安装 requirements-agent.txt")
        question = validate_question(question)
        as_of_value = validate_as_of(as_of)
        security_id = validate_security_id(security)

        document = self.repository.settings()
        provider_id, provider = active_provider(document)
        snapshot = provider_snapshot(provider_id, provider,
                                     int((document or {}).get("config_version") or 0))
        limits_steps = int(provider.get("max_steps") or 6)
        run_id = f"agent_{uuid4().hex[:16]}"
        created_at = now_iso()
        started = time.monotonic()
        recorder = RunRecorder(sink)
        recorder.emit({"type": "run_started", "run_id": run_id,
                       "as_of": as_of_value, "model": snapshot.get("model")})
        run_started = False
        status = "failed"
        answer: str | None = None
        error: str | None = None
        usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}

        try:
            self.repository.start_run({
                "run_id": run_id,
                "question": question,
                "status": "running",
                "as_of": as_of_value,
                "security": security_id,
                "model": snapshot,
                "prompt_version": "agent-assistant-v1",
                "created_at": created_at,
            })
            run_started = True

            model = build_chat_model(provider)
            from .graph import GraphLimits, build_graph, initial_state

            limits = GraphLimits.from_provider(provider)
            context = ToolContext(environment=self.environment, as_of=as_of_value,
                                  database=self.repository.db)
            graph = build_graph(model, self.registry, context, recorder, limits)
            state = initial_state(question, as_of_value, recorder, security_id)
            budget = float(provider.get("timeout_s") or 60) * 2 + 30
            async with self._semaphore:
                result = await asyncio.wait_for(
                    graph.ainvoke(state, config={
                        "recursion_limit": max(8, limits_steps * 2 + 6)}),
                    timeout=budget)
            answer = str(result.get("answer") or "").strip() or None
            usage = _usage(result.get("messages") or [])
            truncated = bool(result.get("truncated"))
            tool_results = list(result.get("tool_results") or [])
            status = summarize_run_status(tool_results, answer=answer, truncated=truncated)
            if status == "failed":
                error = "模型未返回可用答案"
        except asyncio.TimeoutError as exc:
            error = "模型调用超时，请稍后重试或缩短问题"
            raise AgentUnavailable(error) from exc
        except AgentProviderError as exc:
            error = str(exc)
            raise
        except AgentUnavailable:
            error = "模型或依赖不可用"
            raise
        except Exception as exc:  # noqa: BLE001 - 显式转为业务失败
            error = f"{type(exc).__name__}: {exc}"
            LOGGER.exception("Agent run %s failed", run_id)
            raise AgentUnavailable(f"分析失败：{error}") from exc
        finally:
            latency_ms = int((time.monotonic() - started) * 1000)
            if run_started:
                try:
                    self.repository.append_messages(run_id, recorder.messages)
                    self.repository.record_tool_calls(run_id, recorder.tool_calls)
                    self.repository.finish_run(
                        run_id, status,
                        answer=answer,
                        error=error,
                        citations=citations_from(recorder.tool_calls,
                                                 {name: self.registry.label(name)
                                                  for name in self.registry.names()}),
                        warnings=sorted(set(recorder.warnings)),
                        tool_count=len(recorder.tool_calls),
                        latency_ms=latency_ms,
                        model=snapshot,
                        as_of=as_of_value,
                    )
                except Exception:  # noqa: BLE001 - 审计失败不应吞掉业务答案
                    LOGGER.exception("Agent run %s persistence failed", run_id)
            recorder.emit({"type": "run_finished", "run_id": run_id,
                           "status": status, "latency_ms": latency_ms,
                           "error": error})

        if status == "failed":
            raise AgentUnavailable(error or "分析未完成")

        citations = citations_from(
            recorder.tool_calls,
            {name: self.registry.label(name) for name in self.registry.names()})
        return {
            "run_id": run_id,
            "status": status,
            "answer": answer,
            "citations": citations,
            "tool_calls": [{
                "tool": item["tool"], "status": item["status"], "args": item.get("args"),
                "as_of": item.get("as_of"), "source": item.get("source"),
                "elapsed_ms": item.get("elapsed_ms"), "error": item.get("error"),
            } for item in recorder.tool_calls],
            "warnings": sorted(set(recorder.warnings)),
            "usage": usage,
            "as_of": as_of_value,
            "model": snapshot,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }

    async def advice(self, security: Any, run_id: Any = None, *, refresh: bool = False,
                     include_replay: bool = True) -> dict[str, Any]:
        """确定性建议卡 + 可选的模型解读；模型不可用时仍返回卡片。"""
        security_id = validate_security_id(security, required=True)
        from QUANTAXIS.QAFetch.funnel.advice_inputs import FunnelAdviceInputs
        from QUANTAXIS.QAStrategy.funnel.advice import (AdviceUnavailable,
                                                        PROMPT_VERSION,
                                                        advice_hash)
        from QUANTAXIS.QAStrategy.funnel.advice_service import FunnelAdviceService

        inputs = FunnelAdviceInputs(self.repository.db, environment=self.environment)
        service = FunnelAdviceService(inputs)
        try:
            card = await asyncio.to_thread(
                lambda: service.card(security_id, run_id, include_replay))
        except AdviceUnavailable as exc:
            raise AgentUnavailable(str(exc)) from exc
        result: dict[str, Any] = {
            "status": "available", "card": card, "narrative": None,
            "narrative_status": "unavailable", "narrative_error": None,
            "narrative_run_id": None,
        }
        if self.registry is None:
            result["narrative_error"] = "未安装 AI 依赖，仅返回确定性建议卡"
            return result
        try:
            document = self.repository.settings()
            provider_id, provider = active_provider(document)
        except AgentUnavailable as exc:
            result["narrative_error"] = str(exc)
            return result

        snapshot = provider_snapshot(provider_id, provider,
                                     int((document or {}).get("config_version") or 0))
        digest = advice_hash(card)
        if not refresh:
            cached = await asyncio.to_thread(
                self.repository.latest_advice, security_id, card["run_id"], digest,
                snapshot["config_version"])
            if cached and cached.get("answer"):
                result.update(narrative=cached["answer"], narrative_status="cached",
                              narrative_run_id=cached.get("run_id"))
                return result

        started = time.monotonic()
        run_key = f"agent_{uuid4().hex[:16]}"
        payload = {key: value for key, value in card.items() if key != "replay"}
        try:
            from langchain_core.messages import HumanMessage, SystemMessage

            model = build_chat_model(provider)
            response = await asyncio.wait_for(
                model.ainvoke([SystemMessage(content=ADVICE_PROMPT),
                               HumanMessage(content=json.dumps(payload, ensure_ascii=False))]),
                timeout=float(provider.get("timeout_s") or 60) * 2)
            narrative = text_of(response).strip()[:1500]
            if not narrative:
                raise AgentProviderError("模型未返回解读内容")
            latency = int((time.monotonic() - started) * 1000)
            self.repository.start_run({
                "run_id": run_key, "kind": "funnel_advice",
                "question": f"漏斗建议解读 {security_id}", "status": "running",
                "as_of": card.get("as_of_date"), "security": security_id,
                "target_run_id": card.get("run_id"), "advice_hash": digest,
                "model": snapshot, "prompt_version": PROMPT_VERSION,
                "created_at": now_iso(),
            })
            self.repository.append_messages(run_key, [
                {"role": "human", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "ai", "content": narrative},
            ])
            self.repository.finish_run(run_key, "completed", answer=narrative,
                                       latency_ms=latency, tool_count=0)
            result.update(narrative=narrative, narrative_status="generated",
                          narrative_run_id=run_key)
        except Exception as exc:  # noqa: BLE001 - 解读失败不影响卡片
            result["narrative_status"] = "failed"
            result["narrative_error"] = f"{type(exc).__name__}: {exc}"
            LOGGER.warning("Funnel advice narrative failed: %s", exc)
        return result

    async def advice_replay(self, security: Any, horizon: Any = 10) -> dict[str, Any]:
        security_id = validate_security_id(security, required=True)
        try:
            days = max(3, min(int(horizon), 60))
        except (TypeError, ValueError) as exc:
            raise AgentValidationError("horizon 需为 3–60 的整数") from exc
        from QUANTAXIS.QAFetch.funnel.advice_inputs import FunnelAdviceInputs
        from QUANTAXIS.QAStrategy.funnel.advice import AdviceUnavailable
        from QUANTAXIS.QAStrategy.funnel.advice_service import FunnelAdviceService

        service = FunnelAdviceService(FunnelAdviceInputs(
            self.repository.db, environment=self.environment))
        try:
            replay = await asyncio.to_thread(service.replay, security_id, days)
        except AdviceUnavailable as exc:
            raise AgentUnavailable(str(exc)) from exc
        return {"status": "available", "security_id": security_id, "replay": replay}

    async def stream(self, question: Any, as_of: Any = None, security: Any = None):
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

        class _Sink:
            @staticmethod
            def push(event: dict[str, Any]) -> None:
                queue.put_nowait(event)

        task = asyncio.create_task(self.chat(question, as_of=as_of,
                                             security=security, sink=_Sink()))
        try:
            while True:
                if task.done() and queue.empty():
                    break
                getter = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait({getter, task},
                                             return_when=asyncio.FIRST_COMPLETED)
                if getter in done:
                    yield getter.result()
                    continue
                getter.cancel()
                while not queue.empty():
                    yield queue.get_nowait()
                break
            result = await task
            yield {"type": "answer", **result}
        except AgentUnavailable as exc:
            yield {"type": "error", "status": "unavailable", "error": str(exc)}
        except AgentValidationError as exc:
            yield {"type": "error", "status": "failed", "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - SSE 必须给出终止事件
            LOGGER.exception("Agent stream failed")
            yield {"type": "error", "status": "failed", "error": str(exc)}
        finally:
            if not task.done():
                task.cancel()

    # -------------------------------------------------------------------- runs
    def list_runs(self, limit: Any = 50) -> list[dict[str, Any]]:
        return self.repository.list_runs(limit)

    def run_detail(self, run_id: Any) -> dict[str, Any]:
        run_id = validate_run_id(run_id)
        document = self.repository.get_run(run_id)
        if not document:
            raise AgentValidationError("运行记录不存在")
        return {"run": document,
                "messages": self.repository.messages(run_id),
                "tool_calls": self.repository.tool_calls(run_id)}

    def close(self) -> None:
        self._closed = True

