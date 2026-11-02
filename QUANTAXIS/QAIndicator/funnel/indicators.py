"""Strategy-specific source-compatible indicator formulas.

Adapted from thousand-stock-strategies/src/shared/indicators/library.py.
See source_manifest.json for commit, hashes and original function line numbers.
No QUANTAXIS application import or I/O is performed.
"""
from __future__ import annotations
from typing import Tuple
import pandas as pd
import numpy as np

def calculate_macd(close: pd.Series, fast: int=12, slow: int=26, signal: int=9) -> pd.DataFrame:
    """
    计算 MACD 指标

    公式：
    DIF = EMA(fast) - EMA(slow)
    DEA = EMA(DIF, signal)
    MACD柱 = (DIF - DEA) * 2

    Args:
        close: 收盘价序列
        fast: 快线周期（默认12）
        slow: 慢线周期（默认26）
        signal: 信号线周期（默认9）

    Returns:
        DataFrame: 包含 dif, dea, macd_hist 列
    """
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    dif = ema_fast - ema_slow
    dea = dif.ewm(span=signal, adjust=False).mean()
    macd_hist = (dif - dea) * 2
    return pd.DataFrame({'dif': dif, 'dea': dea, 'macd_hist': macd_hist})

def calculate_kdj(high: pd.Series, low: pd.Series, close: pd.Series, n: int=9, m1: int=3, m2: int=3) -> pd.DataFrame:
    """
    计算 KDJ 指标

    公式：
    RSV = (收盘 - N日最低) / (N日最高 - N日最低) * 100
    K = RSV 的 M1 日移动平均
    D = K 的 M2 日移动平均
    J = 3K - 2D

    Args:
        high: 最高价序列
        low: 最低价序列
        close: 收盘价序列
        n: RSV 周期（默认9）
        m1: K 值平滑周期（默认3）
        m2: D 值平滑周期（默认3）

    Returns:
        DataFrame: k, d, j 列
    """
    lowest_low = low.rolling(window=n, min_periods=1).min()
    highest_high = high.rolling(window=n, min_periods=1).max()
    rsv = (close - lowest_low) / (highest_high - lowest_low) * 100
    rsv = rsv.fillna(50)
    k = rsv.ewm(com=m1 - 1, adjust=False).mean()
    d = k.ewm(com=m2 - 1, adjust=False).mean()
    j = 3 * k - 2 * d
    return pd.DataFrame({'k': k, 'd': d, 'j': j})

def calculate_bollinger(close: pd.Series, period: int=20, std_mult: float=2.0) -> pd.DataFrame:
    """
    计算布林带

    公式：
    中轨 = MA(period)
    上轨 = 中轨 + std_mult * STD(period)
    下轨 = 中轨 - std_mult * STD(period)
    带宽 = (上轨 - 下轨) / 中轨
    %B = (价格 - 下轨) / (上轨 - 下轨)

    Returns:
        DataFrame: upper, middle, lower, bandwidth, pct_b
    """
    middle = close.rolling(window=period, min_periods=1).mean()
    std = close.rolling(window=period, min_periods=1).std()
    upper = middle + std_mult * std
    lower = middle - std_mult * std
    bandwidth = (upper - lower) / middle
    pct_b = (close - lower) / (upper - lower)
    return pd.DataFrame({'upper': upper, 'middle': middle, 'lower': lower, 'bandwidth': bandwidth, 'pct_b': pct_b})

def calculate_cci(high: pd.Series, low: pd.Series, close: pd.Series, period: int=20) -> pd.Series:
    """
    计算 CCI 指标

    公式：
    TP = (最高 + 最低 + 收盘) / 3
    MA = TP 的 period 日平均
    MD = TP 与 MA 的平均绝对偏差
    CCI = (TP - MA) / (0.015 * MD)

    Returns:
        Series: CCI 值（通常 -200 到 +200）
    """
    tp = (high + low + close) / 3
    ma = tp.rolling(window=period, min_periods=1).mean()
    md = tp.rolling(window=period, min_periods=1).apply(lambda x: np.mean(np.abs(x - np.mean(x))), raw=True)
    cci = (tp - ma) / (0.015 * md)
    return cci

def calculate_obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    """
    计算 OBV（On Balance Volume）

    公式：
    今日收盘 > 昨日收盘 → OBV = 昨日OBV + 今日成交量
    今日收盘 < 昨日收盘 → OBV = 昨日OBV - 今日成交量
    今日收盘 = 昨日收盘 → OBV 不变

    Returns:
        Series: OBV 值
    """
    obv = pd.Series(0.0, index=close.index)
    for i in range(1, len(close)):
        if close.iloc[i] > close.iloc[i - 1]:
            obv.iloc[i] = obv.iloc[i - 1] + volume.iloc[i]
        elif close.iloc[i] < close.iloc[i - 1]:
            obv.iloc[i] = obv.iloc[i - 1] - volume.iloc[i]
        else:
            obv.iloc[i] = obv.iloc[i - 1]
    return obv

def calculate_adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int=14) -> pd.DataFrame:
    """
    计算 ADX 指标

    Returns:
        DataFrame: adx, plus_di, minus_di
    """
    tr = pd.DataFrame({'hl': high - low, 'hc': abs(high - close.shift(1)), 'lc': abs(low - close.shift(1))}).max(axis=1)
    up_move = high - high.shift(1)
    down_move = low.shift(1) - low
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0)
    atr = tr.rolling(window=period, min_periods=1).mean()
    plus_di = 100 * pd.Series(plus_dm, index=close.index).rolling(period).mean() / atr
    minus_di = 100 * pd.Series(minus_dm, index=close.index).rolling(period).mean() / atr
    dx = 100 * abs(plus_di - minus_di) / (plus_di + minus_di)
    adx = dx.rolling(window=period, min_periods=1).mean()
    return pd.DataFrame({'adx': adx, 'plus_di': plus_di, 'minus_di': minus_di})

def calculate_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int=14) -> pd.Series:
    """
    计算 ATR

    公式：TR = max(高-低, |高-昨收|, |低-昨收|)
    ATR = TR 的 period 日平均

    Returns:
        Series: ATR 值
    """
    tr = pd.DataFrame({'hl': high - low, 'hc': abs(high - close.shift(1)), 'lc': abs(low - close.shift(1))}).max(axis=1)
    atr = tr.rolling(window=period, min_periods=1).mean()
    return atr

def calculate_rsi(close: pd.Series, period: int=14) -> pd.Series:
    """
    计算 RSI

    Returns:
        Series: RSI 值 (0-100)
    """
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0).rolling(window=period, min_periods=1).mean()
    loss = (-delta.where(delta < 0, 0.0)).rolling(window=period, min_periods=1).mean()
    rs = gain / loss.clip(lower=1e-09)
    rsi = 100 - 100 / (1 + rs)
    return rsi

def calculate_ma(close: pd.Series, period: int) -> pd.Series:
    """计算简单移动平均线 (SMA)"""
    return close.rolling(window=period, min_periods=1).mean()

def calculate_ma_diff(close: pd.Series, fast: int=5, slow: int=20) -> pd.Series:
    """
    计算两条均线的百分比差值
    (MA_fast / MA_slow - 1) * 100
    """
    ma_fast = calculate_ma(close, fast)
    ma_slow = calculate_ma(close, slow)
    return (ma_fast / ma_slow - 1) * 100

def calculate_volume_ratio(volume: pd.Series, period: int=5) -> pd.Series:
    """
    计算量比 (当日成交量 / N日均成交量)
    """
    vol_ma = volume.rolling(window=period, min_periods=1).mean()
    return volume / vol_ma.clip(lower=1e-09)
