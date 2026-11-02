"""Five source-trained features with an explicit one-bar shift."""
from __future__ import annotations
import numpy as np
import pandas as pd
from .indicators import calculate_adx, calculate_ma_diff, calculate_rsi, calculate_volume_ratio

FEATURE_NAMES = ('ma5_ma20_diff', 'rsi', 'vol_short_term', 'volume_ratio', 'adx')

def feature_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Source compute_all_factors' five trained factors, not compute_light_features.

    Caller validates identity/date/units. Shift each feature one observed bar,
    retaining the latest row. A NaN latest feature is never replaced by an older row.
    """
    result = frame.copy(deep=True)
    close, volume = result['close'], result['volume']
    result['ma5_ma20_diff'] = calculate_ma_diff(close, 5, 20)
    result['rsi'] = calculate_rsi(close, 14)
    result['vol_short_term'] = volume.rolling(5).mean() / volume.rolling(20).mean().replace(0, np.nan)
    result['volume_ratio'] = calculate_volume_ratio(volume, 5)
    result['adx'] = calculate_adx(result['high'], result['low'], close)['adx']
    result[list(FEATURE_NAMES)] = result[list(FEATURE_NAMES)].shift(1)
    return result
