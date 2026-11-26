"""测试引导：把 ``QUANTAXIS/QAIndicator`` 加入 sys.path，直接导入 ``chan``。"""
from __future__ import annotations

import pathlib
import sys

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
_CHAN_PARENT = _REPO_ROOT / "QUANTAXIS" / "QAIndicator"

if str(_CHAN_PARENT) not in sys.path:
    sys.path.insert(0, str(_CHAN_PARENT))

import chan  # noqa: E402,F401  (在 sys.path 设置后导入)


def zigzag(
    points,
    bars_per_leg: int = 6,
    width: float = 0.5,
    symbol: str = "TEST",
    freq: str = "D",
):
    """把折线点转换为 K 线序列，每段固定根数，保证可成笔。"""
    from datetime import datetime, timedelta

    bars = []
    dt = datetime(2024, 1, 1, 9, 30)
    idx = 0
    prev = float(points[0])
    for target in points[1:]:
        target = float(target)
        for k in range(1, bars_per_leg + 1):
            price = prev + (target - prev) * k / bars_per_leg
            open_ = prev + (target - prev) * (k - 0.5) / bars_per_leg
            bars.append(
                chan.RawBar(
                    symbol=symbol,
                    dt=dt,
                    open=open_,
                    high=max(open_, price) + width,
                    low=min(open_, price) - width,
                    close=price,
                    vol=1000.0,
                    amount=1000.0 * price,
                    freq=freq,
                    idx=idx,
                )
            )
            dt += timedelta(days=1)
            idx += 1
        prev = target
    return bars
