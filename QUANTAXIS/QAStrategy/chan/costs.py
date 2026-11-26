"""交易成本与涨跌停价（策略层，不参与结构计算）。

口径说明
--------
A 股默认规则（可用参数覆盖）：

- 佣金：双边，万 2.5，最低 5 元；
- 印花税：卖出单边，万 5；
- 过户费：双边，十万分之一；
- 滑点：按成交价百分比。

涨跌停价按板块比例对昨收取整到分。ST、科创板、北交所比例不同，
当前由 ``limit_ratio`` 统一配置，后续可按证券身份自动判定。
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["FeeModel", "limit_prices"]


@dataclass(frozen=True)
class FeeModel:
    commission_rate: float = 0.00025
    min_commission: float = 5.0
    stamp_rate: float = 0.0005
    transfer_rate: float = 0.00001
    slippage: float = 0.0005

    def buy_fee(self, amount: float) -> float:
        commission = max(amount * self.commission_rate, self.min_commission)
        transfer = amount * self.transfer_rate
        return round(commission + transfer, 4)

    def sell_fee(self, amount: float) -> float:
        commission = max(amount * self.commission_rate, self.min_commission)
        transfer = amount * self.transfer_rate
        stamp = amount * self.stamp_rate
        return round(commission + transfer + stamp, 4)

    def buy_price(self, price: float) -> float:
        return round(price * (1 + self.slippage), 4)

    def sell_price(self, price: float) -> float:
        return round(price * (1 - self.slippage), 4)


def limit_prices(prev_close: float, ratio: float = 0.10) -> tuple[float, float]:
    """返回 ``(涨停价, 跌停价)``，按分四舍五入。"""
    up = round(prev_close * (1 + ratio) + 1e-9, 2)
    down = round(prev_close * (1 - ratio) + 1e-9, 2)
    return up, down
