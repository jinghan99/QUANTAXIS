"""工具注册表装配：只有下列只读工具可被模型调用。"""

from __future__ import annotations

from . import advice, market, strategies
from .registry import ToolRegistry, ToolSpec


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    for spec in (
        ToolSpec("market_security_profile", "证券简介",
                 "查询证券名称、市场、行业、最新不复权收盘与前复权快照覆盖",
                 market.SecurityArgs, market.security_profile, timeout_s=10),
        ToolSpec("market_bars", "日线行情",
                 "返回 as_of 之前最近 N 个交易日的前复权或不复权日线",
                 market.BarsArgs, market.bars, timeout_s=20),
        ToolSpec("market_calendar", "交易日历",
                 "返回 as_of 之前或之后的交易日列表",
                 market.CalendarArgs, market.calendar, timeout_s=10),
        ToolSpec("strategy_trend_ranking", "趋势榜",
                 "查询中期趋势榜或趋势启动榜在 as_of 之前最近一次结果",
                 strategies.TrendArgs, strategies.trend_ranking, timeout_s=15),
        ToolSpec("strategy_funnel_candidates", "漏斗候选",
                 "查询最近一次漏斗扫描的候选与信号",
                 strategies.FunnelArgs, strategies.funnel_candidates, timeout_s=15),
        ToolSpec("signals_recent", "近期信号",
                 "查询信号消息中心最近的消息",
                 strategies.SignalsArgs, strategies.recent_signals, timeout_s=10),
        ToolSpec("system_readiness", "系统数据就绪",
                 "查询主要行情与研究集合的文档数量，判断数据是否已采集",
                 strategies._ReadinessArgs, strategies.system_readiness, timeout_s=10),
        ToolSpec("funnel_advice", "漏斗建议卡",
                 "生成某只证券的研究级建议卡（档位、入场区、失效价、目标价、风险）",
                 advice.AdviceArgs, advice.funnel_advice, timeout_s=20),
    ):
        registry.register(spec)
    return registry


__all__ = ["ToolRegistry", "ToolSpec", "build_default_registry"]
