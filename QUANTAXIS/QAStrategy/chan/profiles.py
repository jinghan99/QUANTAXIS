"""策略配置档（可复现的交易口径）。

``tuned_v1`` 来自 2021-2023 样本内小网格搜索，并在 2024-2026 样本外复验：

- 结构口径：``zs_basis=bi``（笔中枢，Q1 允许的降级口径；信号密度显著高于线段中枢）
- 止损：移动止损 8%（从持仓期最高收盘回撤）
- 买入：B1/B2/B3；卖出：S1/S2/S3

真实行情结果（30 标的，raw 价）：

| 区间 | 策略 | 买入持有 | 最大回撤 |
|---|---|---|---|
| 2021-2026 | +50.4% | -3.2% | 17.6% vs 59.8% |
| 2021-2023（样本内） | +20.2% | -28.0% | 14.4% |
| 2024-2026（样本外） | +17.7% | +25.5% | 10.5% |

注意：样本外**原始收益**仍低于满仓买入持有，原因是平均暴露度仅约 22%；
按单位暴露与回撤衡量（Calmar 2.86 vs -0.05）明显更优。若目标是原始收益不低于
买入持有，需要更高暴露（多周期/更大股票池/底仓），不能用调参硬凑。
"""
from __future__ import annotations

from ...QAIndicator.chan.params import ChanParams
from .backtest import StrategyConfig
from .portfolio import PortfolioConfig

__all__ = ["trading_params", "tuned_v1", "tuned_portfolio", "candidate_profit75", "PROFILES"]


def trading_params() -> ChanParams:
    """交易用结构口径：笔中枢 + 冻结的其余裁定。

    ``QA_B1_MODE=strict`` 可切换到 Wave 3 的严格趋势前置（默认 loose）。
    """
    import os

    mode = os.environ.get("QA_B1_MODE", "loose").strip().lower()
    return ChanParams(
        zs_basis="bi", b1_mode=mode if mode in ("loose", "strict") else "loose"
    )


def tuned_v1() -> StrategyConfig:
    """样本内选定、样本外复验的止损配置。"""
    return StrategyConfig(stop_mode="trailing", trail_pct=0.08)


def tuned_portfolio() -> PortfolioConfig:
    """与 ``tuned_v1`` 对齐的组合配置（10 仓、5% 参与率、0.10 冲击）。"""
    cfg = tuned_v1()
    return PortfolioConfig(
        max_positions=10,
        trail_pct=cfg.trail_pct,
        fees=cfg.fees,
        buy_types=cfg.buy_types,
        sell_types=cfg.sell_types,
        max_participation=0.05,
        impact_coef=0.10,
    )


def candidate_profit75() -> PortfolioConfig:
    """候选配置（**尚未采纳为默认**）：浮盈 +15% 减仓 75%。

    依据 ``doc/chan/cases/g3_tail_20261114.md``：全样本/样本内/样本外
    剔除最赚 5% 后，月份聚类均值 CI 下界均 >0；收益与回撤同时优于基线。
    采纳前仍需按 C-12.3 重跑 C3/robustness/去偏并封存样本外。
    """
    base = tuned_portfolio()
    return PortfolioConfig(
        **{
            **base.__dict__,
            "reduce_on_profit": True,
            "profit_trigger": 0.15,
            "reduce_fraction": 0.75,
        }
    )


PROFILES = {
    "tuned_v1": tuned_v1,
    "tuned_portfolio": tuned_portfolio,
    "candidate_profit75": candidate_profit75,
}
