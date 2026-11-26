"""缠论相关的持久化能力（自选关注）。

结构计算见 ``QUANTAXIS.QAIndicator.chan``，行情读取见 ``QUANTAXIS.QAFetch.chan``。
"""
from .watchlist import COLLECTION, SECURITY_ID_RE, WatchlistError, WatchlistRepository

__all__ = ["COLLECTION", "SECURITY_ID_RE", "WatchlistError", "WatchlistRepository"]
