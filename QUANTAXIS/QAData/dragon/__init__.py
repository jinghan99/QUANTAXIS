"""Dragon strategy data structures and A-share security identity helpers.

This package is imported by ``QAFetch``/``QAIndicator``/``QAStrategy`` without
importing the ``QUANTAXIS`` top-level package (which has MongoDB side effects in
tests). Keep it dependency-free apart from the standard library.
"""
from __future__ import annotations

from .bars import Bar, market_of, normalize_security_id, split_security_id, to_float

__all__ = [
    "Bar",
    "market_of",
    "normalize_security_id",
    "split_security_id",
    "to_float",
]
