"""缠论策略最小闭环：信号 → 目标仓位 → 撮合 → 绩效。

时序约定
--------
- ``t`` 收盘后产生信号；
- ``t+1`` 开盘按信号方向下单；
- 买入后最早 ``t+2`` 开盘可卖（T+1）；
- 一字涨停不买、一字跌停不卖；
- 失效价止损：收盘价跌破信号的 ``price_invalidate`` 时，下一开盘卖出；
- 移动止损：收盘价从持仓期最高收盘回撤超过 ``trail_pct`` 时，下一开盘卖出。

只做单标的、多头、全仓；不加仓、不做空。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from ...QAIndicator.chan.engine import ChanResult
from ...QAIndicator.chan.signals import Signal
from .broker import Account, Broker, Trade
from .costs import FeeModel
from .metrics import Metrics, compute_metrics

__all__ = ["StrategyConfig", "BacktestResult", "run_backtest"]


@dataclass
class StrategyConfig:
    initial_cash: float = 100_000.0
    limit_ratio: float = 0.10
    lot: int = 100
    buy_types: Tuple[str, ...] = ("B1", "B2", "B3")
    sell_types: Tuple[str, ...] = ("S1", "S2", "S3")
    use_stop_loss: bool = True
    stop_mode: str = "signal"  # signal / none / buffer / trailing
    stop_buffer: float = 0.0  # buffer 模式：跌破失效价再让出 buffer
    trail_pct: float = 0.08  # trailing 模式：从最高收盘回撤比例
    exit_on_signal: bool = True
    fees: FeeModel = field(default_factory=FeeModel)


@dataclass
class BacktestResult:
    equity: List[float]
    exposure: List[int]
    trades: List[Trade]
    metrics: Metrics
    account: Account
    signals_used: List[dict] = field(default_factory=list)
    rejections: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "metrics": self.metrics.to_dict(),
            "trades": [t.to_dict() for t in self.trades],
            "equity_curve": [round(v, 2) for v in self.equity],
            "signals_used": self.signals_used,
            "rejections": self.rejections,
        }


def _pending_from_signal(sig: Signal, cfg: StrategyConfig) -> Optional[str]:
    if sig.type in cfg.buy_types:
        return "buy"
    if sig.type in cfg.sell_types:
        return "sell"
    return None


def limit_ratio_for(symbol: str, default: float = 0.10) -> float:
    """按板块返回涨跌停比例（A 股 2020 年后规则）。"""
    code = symbol[-6:]
    if symbol.startswith("SH") and code.startswith("688"):
        return 0.20
    if symbol.startswith("SZ") and code.startswith(("300", "301")):
        return 0.20
    if symbol.startswith("BJ"):
        return 0.30
    return default


def run_backtest(
    result: ChanResult,
    cfg: StrategyConfig | None = None,
    bars: Sequence | None = None,
) -> BacktestResult:
    cfg = cfg or StrategyConfig()
    bars = list(bars if bars is not None else result.bars_raw)
    if not bars:
        raise ValueError("bars 不能为空")

    # 只使用“可知时间”：dt_confirm；缺失则视为不可交易（末尾未确认结构）
    signals_by_dt: Dict[object, List[Signal]] = {}
    for s in result.signals:
        if s.dt_confirm is None:
            continue
        signals_by_dt.setdefault(s.dt_confirm, []).append(s)

    account = Account(cash=cfg.initial_cash)
    broker = Broker(
        account,
        cfg.fees,
        limit_ratio_for(getattr(result, "symbol", "") or "", cfg.limit_ratio),
        cfg.lot,
    )

    equity: List[float] = []
    exposure: List[int] = []
    rejections: List[dict] = []
    used: List[dict] = []

    # (side, signal, reason, 触发阈值, 持仓期峰值)
    pending: Optional[Tuple[
        str, Optional[Signal], str, Optional[float], Optional[float]
    ]] = None
    stop_price: Optional[float] = None
    entry_price: Optional[float] = None
    peak_price: Optional[float] = None

    for i, bar in enumerate(bars):
        prev_close = bars[i - 1].close if i > 0 else bar.open

        # 1) 执行上一根 K 线收盘后挂出的单（今日开盘）
        if pending is not None:
            side, sig, reason, trigger_price, peak = pending
            if side == "buy":
                trade = broker.buy(
                    bar.dt, bar.open, prev_close, reason, sig.uid if sig else ""
                )
                if trade is None:
                    rejections.append(
                        {"dt": bar.dt.isoformat(sep=" "), "side": "buy", "reason": reason}
                    )
                else:
                    used.append({"uid": sig.uid, "type": sig.type, "dt": bar.dt.isoformat(sep=" ")})
                    stop_price = sig.price_invalidate if sig else None
                    entry_price = trade.price
                    peak_price = bar.close
            else:
                trade = broker.sell(
                    bar.dt, bar.open, prev_close, reason, sig.uid if sig else "",
                    stop_price=trigger_price, peak_price=peak,
                )
                if trade is None:
                    rejections.append(
                        {"dt": bar.dt.isoformat(sep=" "), "side": "sell", "reason": reason}
                    )
                else:
                    stop_price = None
                    entry_price = None
                    peak_price = None
            pending = None

        # 2) 收盘止损检查
        if not account.position.empty:
            if peak_price is not None:
                peak_price = max(peak_price, bar.close)
            triggered = False
            threshold: Optional[float] = None
            stop_reason = ""
            if cfg.use_stop_loss and cfg.stop_mode != "none":
                if cfg.stop_mode == "signal" and stop_price is not None:
                    threshold = stop_price
                    triggered = bar.close < threshold
                    stop_reason = "invalidation_stop"
                elif cfg.stop_mode == "buffer" and stop_price is not None:
                    threshold = stop_price * (1 - cfg.stop_buffer)
                    triggered = bar.close < threshold
                    stop_reason = "invalidation_stop"
                elif cfg.stop_mode == "trailing" and peak_price is not None:
                    threshold = peak_price * (1 - cfg.trail_pct)
                    triggered = bar.close < threshold
                    stop_reason = "trailing_stop"
            if triggered:
                pending = ("sell", None, stop_reason, threshold, peak_price)

        # 3) 记录当日净值
        equity.append(account.equity(bar.close))
        exposure.append(1 if not account.position.empty else 0)

        # 4) 收盘后根据信号挂下一日单
        if pending is None:
            for sig in signals_by_dt.get(bar.dt, []):
                side = _pending_from_signal(sig, cfg)
                if side == "buy" and account.position.empty:
                    pending = ("buy", sig, sig.type, None, None)
                    break
                if side == "sell" and cfg.exit_on_signal and not account.position.empty:
                    pending = ("sell", sig, sig.type, None, None)
                    break

    metrics = compute_metrics(equity, exposure, account.trades)
    return BacktestResult(
        equity=equity,
        exposure=exposure,
        trades=account.trades,
        metrics=metrics,
        account=account,
        signals_used=used,
        rejections=rejections,
    )
