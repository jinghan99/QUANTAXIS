"""漏斗建议卡工具：把确定性建议提供给对话助手。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..contracts import ToolContext, ToolResult, validate_security_id


class AdviceArgs(BaseModel):
    security: str = Field(description="证券代码，格式 SH:600000")
    run_id: str | None = Field(default=None, description="可选：指定扫描运行 ID")


def funnel_advice(args: AdviceArgs, context: ToolContext) -> ToolResult:
    from QUANTAXIS.QAFetch.funnel.advice_inputs import FunnelAdviceInputs
    from QUANTAXIS.QAStrategy.funnel.advice import AdviceUnavailable
    from QUANTAXIS.QAStrategy.funnel.advice_service import FunnelAdviceService

    security_id = validate_security_id(args.security, required=True)
    service = FunnelAdviceService(FunnelAdviceInputs(context.database,
                                                     environment=context.environment))
    try:
        card: dict[str, Any] = service.card(security_id, args.run_id, include_replay=False)
    except AdviceUnavailable as exc:
        return ToolResult(tool="funnel_advice", status="unavailable",
                          as_of=context.as_of, error=str(exc))
    return ToolResult(tool="funnel_advice", status="ok", data=card,
                      as_of=card.get("as_of_date") or context.as_of,
                      source="funnel_scan_runs/funnel_scan_candidates")
