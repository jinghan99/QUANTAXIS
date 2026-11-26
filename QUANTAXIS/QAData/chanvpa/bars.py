"""ChanVPA 序列适配：把已校验的前复权帧转成缠论 ``RawBar`` 序列。

职责边界（``AGENTS.md`` 第 4.1 节）：只做**数据形态与一致性校验**，
不做取数、不做复权计算、不做结构计算、不写数据库。

为什么需要这一层
----------------
缠论引擎接受 ``RawBar`` 序列，VPA 校验产出 ``pandas.DataFrame``。
两者若直接互转而不校验，很容易出现：日期是 ``Timestamp``、价格未复权、
成交量单位是手而不是股、``as_of`` 之后的行混入窗口。本模块把这些
隐性假设变成显式断言，任何一项不成立都抛 :class:`ChanVpaBarsError`，
由调用方落 ``status="unavailable"``，**不允许静默回退**。
"""
from __future__ import annotations

from datetime import date, datetime, time
from hashlib import sha256
import re
from typing import Any, Sequence

import numpy as np
import pandas as pd

from QUANTAXIS.QAIndicator.chan.bars import RawBar

__all__ = [
    "REQUIRED_COLUMNS",
    "ChanVpaBarsError",
    "assert_series_match",
    "frame_fingerprint",
    "normalize_security_id",
    "slice_as_of",
    "to_raw_bars",
]

#: ``prepare_bars`` 输出的必需列（volume 单位必须在入参显式声明为股）。
REQUIRED_COLUMNS = (
    "date",
    "security_id",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
)

_PRICE_COLUMNS = ("open", "high", "low", "close")
_SECURITY_PATTERN = re.compile(r"^(SH|SZ|BJ):?(\d{6})$")
_MARKET_SEPARATOR = ":"
_SUPPORTED_VOLUME_UNITS = ("shares",)


class ChanVpaBarsError(ValueError):
    """序列不满足 ChanVPA 契约；调用方必须显式标记 ``unavailable``。"""

    status = "unavailable"


def normalize_security_id(value: Any) -> str:
    """规范证券身份为 ``MARKET:CODE``；接受 ``SH600000`` 与 ``SH:600000``。"""
    text = str(value or "").strip().upper()
    match = _SECURITY_PATTERN.fullmatch(text)
    if match is None:
        raise ChanVpaBarsError(f"证券身份不合法：{value!r}（需 SH/SZ/BJ + 6 位代码）")
    market, code = match.groups()
    return f"{market}{_MARKET_SEPARATOR}{code}"


def _symbol_of(security_id: str) -> str:
    """缠论 ``RawBar.symbol`` 沿用无冒号形式（与既有 loader 一致）。"""
    return security_id.replace(_MARKET_SEPARATOR, "")


def to_raw_bars(
    frame: pd.DataFrame,
    *,
    security_id: str,
    freq: str = "D",
    volume_unit: str = "shares",
) -> list[RawBar]:
    """把前复权日线帧转为 ``RawBar`` 列表（``dt`` 取该日 00:00）。

    ``volume_unit`` 必须显式声明为 ``shares``：``prepare_bars`` 已把原始
    百股手换算成股，若这里再乘 100 会重复换算。
    """
    canonical = normalize_security_id(security_id)
    if volume_unit not in _SUPPORTED_VOLUME_UNITS:
        raise ChanVpaBarsError(
            f"volume_unit 必须为 {_SUPPORTED_VOLUME_UNITS}，实际 {volume_unit!r}"
        )
    if not isinstance(frame, pd.DataFrame):
        raise ChanVpaBarsError("输入必须为 pandas.DataFrame")
    if not frame.columns.is_unique:
        raise ChanVpaBarsError("输入列名必须唯一")
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ChanVpaBarsError(f"缺少必需列：{missing}")
    if len(frame) == 0:
        raise ChanVpaBarsError("输入序列为空，不能生成结构输入")

    ordered = frame.loc[:, list(REQUIRED_COLUMNS)]
    days = list(ordered["date"])
    for day in days:
        if type(day) is not date:
            raise ChanVpaBarsError(
                f"date 必须是 datetime.date（不是 Timestamp/字符串）：{day!r}"
            )
    if tuple(sorted(set(days))) != tuple(days):
        raise ChanVpaBarsError("date 必须严格递增且不重复")

    identities = {normalize_security_id(value) for value in ordered["security_id"]}
    if identities != {canonical}:
        raise ChanVpaBarsError(f"security_id 与请求不一致：{sorted(identities)} != {canonical}")

    numeric = ordered.loc[:, list(_PRICE_COLUMNS) + ["volume", "amount"]]
    for column in numeric.columns:
        dtype = numeric[column].dtype
        if (not pd.api.types.is_numeric_dtype(dtype)
                or pd.api.types.is_bool_dtype(dtype)
                or pd.api.types.is_complex_dtype(dtype)):
            raise ChanVpaBarsError(f"{column} 必须为实数数值列，实际 {dtype}")
    matrix = numeric.to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(matrix).all():
        raise ChanVpaBarsError("OHLC/成交量/成交额存在非有限值")
    if (matrix <= 0).any():
        raise ChanVpaBarsError("OHLC/成交量/成交额必须为正数")

    highs = ordered["high"].to_numpy(dtype=float)
    lows = ordered["low"].to_numpy(dtype=float)
    opens = ordered["open"].to_numpy(dtype=float)
    closes = ordered["close"].to_numpy(dtype=float)
    if (highs < np.maximum.reduce([opens, closes, lows])).any():
        raise ChanVpaBarsError("非法 OHLC：high 小于 open/close/low")
    if (lows > np.minimum.reduce([opens, closes, highs])).any():
        raise ChanVpaBarsError("非法 OHLC：low 大于 open/close/high")

    volumes = ordered["volume"].to_numpy(dtype=float)
    amounts = ordered["amount"].to_numpy(dtype=float)
    symbol = _symbol_of(canonical)
    return [
        RawBar(
            symbol=symbol,
            dt=datetime.combine(day, time.min),
            open=float(opens[index]),
            high=float(highs[index]),
            low=float(lows[index]),
            close=float(closes[index]),
            vol=float(volumes[index]),
            amount=float(amounts[index]),
            freq=freq,
            idx=index,
        )
        for index, day in enumerate(days)
    ]


def slice_as_of(frame: pd.DataFrame, as_of_date: date) -> pd.DataFrame:
    """截取 ``date <= as_of_date`` 的行，并要求 ``as_of_date`` 是最后一行。

    这是防止前视的硬约束：结构窗口必须以决策日为最后一条已完成日线。
    """
    if type(as_of_date) is not date:
        raise ChanVpaBarsError(f"as_of_date 必须是 datetime.date：{as_of_date!r}")
    if not isinstance(frame, pd.DataFrame):
        raise ChanVpaBarsError("输入必须为 pandas.DataFrame")
    if "date" not in frame.columns:
        raise ChanVpaBarsError("缺少必需列：['date']")
    selected = frame.loc[frame["date"] <= as_of_date].copy(deep=True).reset_index(drop=True)
    if selected.empty:
        raise ChanVpaBarsError(f"{as_of_date} 之前没有可用日线")
    last = selected["date"].iloc[-1]
    if last != as_of_date:
        raise ChanVpaBarsError(
            f"as_of {as_of_date} 不是窗口内最后一条日线（实际 {last}）；"
            "数据未覆盖或请求了非交易日"
        )
    return selected


def assert_series_match(
    frame: pd.DataFrame,
    bars: Sequence[RawBar],
    *,
    relative_tolerance: float = 1e-6,
) -> None:
    """核对 ``RawBar`` 序列与来源帧逐行一致（防止两套序列漂移）。"""
    if len(frame) != len(bars):
        raise ChanVpaBarsError(f"序列长度不一致：frame={len(frame)} bars={len(bars)}")
    days = list(frame["date"])
    for index, bar in enumerate(bars):
        day = days[index]
        if bar.dt.date() != day:
            raise ChanVpaBarsError(f"第 {index} 行日期不一致：{bar.dt.date()} != {day}")
        if bar.idx != index:
            raise ChanVpaBarsError(f"第 {index} 行 idx 不一致：{bar.idx}")
        for column in _PRICE_COLUMNS + ("volume", "amount"):
            expected = float(frame[column].iloc[index])
            actual = float(getattr(bar, "vol" if column == "volume" else column))
            if not np.isclose(actual, expected, rtol=relative_tolerance, atol=relative_tolerance):
                raise ChanVpaBarsError(
                    f"第 {index} 行 {column} 不一致：{actual} != {expected}"
                )


def frame_fingerprint(frame: pd.DataFrame, *, ndigits: int = 6) -> str:
    """来源序列指纹（含日期、身份与 OHLCV/额），用于幂等与缓存键。"""
    if not isinstance(frame, pd.DataFrame):
        raise ChanVpaBarsError("输入必须为 pandas.DataFrame")
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise ChanVpaBarsError(f"缺少必需列：{missing}")
    rows = []
    for record in frame.loc[:, list(REQUIRED_COLUMNS)].itertuples(index=False):
        day, security, open_, high, low, close, volume, amount = record
        rows.append([
            day.isoformat() if type(day) is date else str(day),
            normalize_security_id(security),
            round(float(open_), ndigits),
            round(float(high), ndigits),
            round(float(low), ndigits),
            round(float(close), ndigits),
            round(float(volume), ndigits),
            round(float(amount), ndigits),
        ])
    payload = repr(rows).encode("utf-8")
    return sha256(payload).hexdigest()
