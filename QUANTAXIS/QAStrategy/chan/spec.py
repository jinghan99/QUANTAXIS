"""策略规格：把 tuned_v1 固化为可执行、可复核的契约。

用途：
1. 作为代码与文档的唯一事实来源（参数、规则、执行约束）；
2. 供接口/前端展示；
3. 单测断言“规格 == 实际配置”，防止文档与代码漂移。
"""
from __future__ import annotations

from typing import Dict

from ...QAIndicator.chan.params import ChanParams
from .backtest import StrategyConfig
from .portfolio import PortfolioConfig
from .profiles import trading_params, tuned_portfolio, tuned_v1

__all__ = ["SPEC_ID", "build_spec", "current_spec"]

SPEC_ID = "chan-tuned-v1"


def build_spec(params: ChanParams, cfg: StrategyConfig, pcfg: PortfolioConfig) -> Dict[str, object]:
    """由实际参数对象生成规格（保证与代码一致）。"""
    return {
        "id": SPEC_ID,
        "params_hash": params.params_hash(),
        "structure": {
            "zs_basis": params.zs_basis,
            "bi_mode": params.bi_mode,
            "xd_mode": params.xd_mode,
            "zs_mode": params.zs_mode,
            "bc_basis": params.bc_basis,
            "confirm_mode": params.confirm_mode,
            "min_level": params.min_level,
        },
        "signals": {
            "buy": list(cfg.buy_types),
            "sell": list(cfg.sell_types),
            "confirmation": "breakout（信号 bar 极值被突破后才可交易）",
        },
        "sizing": {
            "initial_cash": cfg.initial_cash,
            "max_positions": pcfg.max_positions,
            "target_weight": "equity / max_positions",
            "lot": cfg.lot,
        },
        "execution": {
            "entry": "next_bar_open",
            "exit": "next_bar_open",
            "t_plus_one": True,
            "limit_up": "reject_buy",
            "limit_down": "defer_sell",
        },
        "risk": {
            "trailing_stop": cfg.trail_pct,
            "invalidate_price": "signal.price_invalidate",
            "max_participation": pcfg.max_participation,
            "impact_coef": pcfg.impact_coef,
            "stop_check": "每根 bar 收盘价相对持仓期最高收盘",
        },
        "fees": {
            "commission_rate": cfg.fees.commission_rate,
            "min_commission": cfg.fees.min_commission,
            "stamp_rate": cfg.fees.stamp_rate,
            "transfer_rate": cfg.fees.transfer_rate,
            "slippage": cfg.fees.slippage,
        },
        "states": {
            "no_position": "等待 B1/B2/B3",
            "pending_buy": "次日开盘买入（受并发/现金/涨跌停约束）",
            "holding": "移动止损或 S1/S2/S3 离场",
            "cooldown": "无（卖出后可直接响应新买点）",
        },
        # 可选风控开关：默认全关，已用日线 10 单元/60min 交叉检验，结论见
        # doc/chan/DIAGNOSIS-60M.md §5/§6、doc/chan/STRATEGY-SPEC-v1.md §6
        "risk_switches": {
            "max_daily_entries": {
                "default": pcfg.max_daily_entries,
                "status": "optional_off",
                "evidence": "60min 小幅改善（+0.57%→+1.67%）；日线 OOS 10 单元中位收益 170.4%→142.3%（cap2）/165.6%（cap5），不采用为默认",
            },
            "stop_on_low": {
                "default": pcfg.stop_on_low,
                "status": "optional_off",
                "evidence": "按止损价成交时日线中位 57.6%（基线 170.4%）、回撤 23.3%，否决；次日开盘成交的 +264% 属成交价假设artifact，不得引用",
            },
            "stop_fill": {
                "default": pcfg.stop_fill,
                "status": "required_when_stop_on_low",
                "evidence": "启用 stop_on_low 时必须用 trigger 成交价，禁止用次日开盘价回测",
            },
        },
        "risk_thresholds": {
            "max_drawdown_alert": 0.20,
            "single_trade_loss_alert": 0.05,
        },
    }


def current_spec() -> Dict[str, object]:
    return build_spec(trading_params(), tuned_v1(), tuned_portfolio())
