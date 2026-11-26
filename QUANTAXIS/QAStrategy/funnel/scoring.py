"""Pure scoring components adapted from the source funnel.

Formula provenance and deliberate fail-closed differences are in source_manifest.json.
No cache, filesystem data lookup, model inference, network or database calls occur.
"""
from __future__ import annotations
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from .contracts import GateMode, FunnelSignal, InputUnavailable, FundamentalInput, SectorInput, MarketInput

def _indicator_library(indicators: Any | None):
    if indicators is None:
        from QUANTAXIS.QAIndicator.funnel import indicators as canonical
        return canonical
    return indicators

def profile_from_bars(df: pd.DataFrame, indicators: Any | None=None) -> dict[str, Any]:
    """Source five-profile formulas using only the supplied as-of bar window.

    Cached profiles and source default-profile exception paths are excluded.
    """
    indicators = _indicator_library(indicators)
    close_arr = df['close']
    high_arr = df['high']
    low_arr = df['low']
    vol_arr = df['volume']
    ma5_val = indicators.calculate_ma(close_arr, 5).iloc[-1]
    ma20_val = indicators.calculate_ma(close_arr, 20).iloc[-1]
    ma_diff = indicators.calculate_ma_diff(close_arr, 5, 20).iloc[-1]
    rsi_val = indicators.calculate_rsi(close_arr, 14).iloc[-1]
    recent_200 = close_arr.tail(200)
    price_pos = (close_arr.iloc[-1] - recent_200.min()) / (recent_200.max() - recent_200.min() + 1e-09)
    w_trend = price_pos * 0.4 + max(0, min(1, (ma_diff + 5) / 10)) * 0.6
    w_trend = max(0.15, min(0.85, w_trend))
    bb_df = indicators.calculate_bollinger(close_arr, 20)
    bb_width_ma5 = bb_df['bandwidth'].iloc[-1]
    bb_width_prev = bb_df['bandwidth'].iloc[-6] if len(bb_df) >= 26 else bb_width_ma5
    bb_squeezing = bb_width_ma5 < bb_width_prev * 0.9
    adx_df = indicators.calculate_adx(high_arr, low_arr, close_arr, 14)
    adx_val = float(adx_df['adx'].iloc[-1])
    vol_ratio = indicators.calculate_volume_ratio(vol_arr, 5).iloc[-1]
    if rsi_val > 70 and bb_squeezing and (vol_ratio > 1.5):
        profile = 'breakout'
        w_trend_adj = w_trend
    elif 55 <= rsi_val <= 80 and w_trend > 0.55 and (adx_val > 25):
        profile = 'strong'
        w_trend_adj = w_trend * 1.1
    elif w_trend > 0.65 and adx_val > 20:
        profile = 'trending'
        w_trend_adj = w_trend
    elif w_trend < 0.35 or rsi_val < 40:
        profile = 'reversion'
        w_trend_adj = w_trend * 0.7
    else:
        profile = 'mixed'
        w_trend_adj = w_trend
    w_trend_adj = max(0.1, min(0.9, w_trend_adj))
    values = [ma5_val, ma20_val, ma_diff, rsi_val, price_pos, adx_val, vol_ratio, bb_width_ma5, bb_width_prev]
    if not np.isfinite(values).all():
        raise InputUnavailable('profile: nonfinite indicator')
    return {'type': profile, 'profile_type': profile, 'w_trend': round(w_trend_adj, 3), 'w_reversion': round(1 - w_trend_adj, 3), 'trend_score': round(w_trend, 3)}

def technical_score(df: pd.DataFrame, profile_info: dict[str, Any], indicators: Any | None=None,
                    minimum_bars: int = 200) -> Tuple[float, str, Dict]:
    """
        技术面评分 v2 — 画像感知双轨评分

        分类先行，指标适配：
        - Step 0: 先用 StockProfiler 识别股票类型（trending/reversion/mixed）
        - Step 1: 双轨并行计算（trend_score + reversion_score）
        - Step 2: 按 w_trend 权重混合得到最终分

        权重规则（经 2026-04-02 标签验证）：
          w_trend = profile.trend_score（0~1，越高越偏趋势型）
          w_trend > 0.65 → 趋势型主导（ADX/MA/DCI 权重高）
          w_trend < 0.35 → 回归型主导（RSI/BB/CCI 权重高）
          0.35-0.65     → 混合型（两者均衡）

        禁用指标：pct_change_5d/20d（数据重叠，与未来收益计算泄漏）

        Returns:
            (score 0-100, reason, details)
        """
    indicators = _indicator_library(indicators)
    if df.empty or len(df) < int(minimum_bars):
        raise InputUnavailable(f'technical: {minimum_bars} completed bars required')
    w_trend = profile_info['w_trend']
    w_reversion = 1 - w_trend
    profile_type = profile_info['type']
    trend_score = 50.0
    reversion_score = 50.0
    trend_reasons = []
    reversion_reasons = []
    details = {'profile_type': profile_type, 'w_trend': round(w_trend, 3), 'w_reversion': round(w_reversion, 3), 'signal_from': 'profile_aware_v2'}
    close = df['close']
    high = df['high']
    low = df['low']
    volume = df['volume']
    rsi = indicators.calculate_rsi(close, 14)
    rsi_val = rsi.iloc[-1]
    details['rsi'] = round(rsi_val, 1)
    if rsi_val < 30:
        reversion_score += 20 * (1 + w_reversion * 0.5)
        trend_score += 5 * w_trend
        reversion_reasons.append(f'RSI={rsi_val:.0f}超卖')
    elif rsi_val < 40:
        reversion_score += 10 * (1 + w_reversion * 0.3)
        trend_score += 3 * w_trend
        reversion_reasons.append(f'RSI={rsi_val:.0f}偏低')
    elif rsi_val > 70:
        reversion_score -= 15 * (1 + w_reversion * 0.5)
        trend_score -= 5 * w_trend
        reversion_reasons.append(f'RSI={rsi_val:.0f}超买')
    elif rsi_val > 60:
        reversion_score -= 5 * (1 + w_reversion * 0.3)
        trend_score -= 3 * w_trend
    macd_df = indicators.calculate_macd(close)
    dif = macd_df['dif']
    dea = macd_df['dea']
    details['macd_dif'] = round(dif.iloc[-1], 4)
    details['macd_dea'] = round(dea.iloc[-1], 4)
    if len(dif) >= 2:
        if dif.iloc[-1] > dea.iloc[-1] and dif.iloc[-2] <= dea.iloc[-2]:
            trend_score += 15 * (1 + w_trend * 0.5)
            reversion_score += 8 * (1 + w_reversion * 0.3)
            trend_reasons.append('MACD金叉')
        elif dif.iloc[-1] > dea.iloc[-1]:
            trend_score += 5 * (1 + w_trend * 0.3)
            reversion_score += 3
            trend_reasons.append('MACD多头')
        elif dif.iloc[-1] < dea.iloc[-1] and dif.iloc[-2] >= dea.iloc[-2]:
            trend_score -= 10 * (1 + w_trend * 0.5)
            reversion_score -= 5
            trend_reasons.append('MACD死叉')
    ma5 = indicators.calculate_ma(close, 5)
    ma20 = indicators.calculate_ma(close, 20)
    ma60 = indicators.calculate_ma(close, 60) if len(close) >= 60 else ma20
    ma_diff_val = indicators.calculate_ma_diff(close, 5, 20).iloc[-1]
    details['ma5_ma20_diff'] = round(ma_diff_val, 2)
    details['ma20'] = round(ma20.iloc[-1], 2)
    details['price_vs_ma20'] = round((close.iloc[-1] / ma20.iloc[-1] - 1) * 100, 1)
    if close.iloc[-1] > ma5.iloc[-1] > ma20.iloc[-1] > ma60.iloc[-1]:
        trend_score += 15 * (1 + w_trend * 0.6)
        reversion_score += 5
        trend_reasons.append('均线多头排列')
    elif ma_diff_val > 3:
        trend_score += 15 * (1 + w_trend * 0.5)
        reversion_score += 5
        trend_reasons.append(f'均线多头强化({ma_diff_val:+.1f}%)')
    elif ma_diff_val > 0:
        trend_score += 8 * (1 + w_trend * 0.4)
        reversion_score += 5
        trend_reasons.append(f'均线偏多({ma_diff_val:+.1f}%)')
    elif ma_diff_val < -3:
        trend_score -= 15 * (1 + w_trend * 0.5)
        reversion_score -= 10
        trend_reasons.append(f'均线空头排列({ma_diff_val:+.1f}%)')
    elif ma_diff_val < 0:
        trend_score -= 8 * (1 + w_trend * 0.4)
        reversion_score -= 5
        trend_reasons.append(f'均线偏空({ma_diff_val:+.1f}%)')
    bb = indicators.calculate_bollinger(close)
    pct_b = bb['pct_b'].iloc[-1]
    details['bb_pct_b'] = round(pct_b, 2)
    if pct_b < 0:
        reversion_score += 10 * (1 + w_reversion * 0.5)
        trend_score += 3 * w_trend
        reversion_reasons.append('触及布林下轨')
    elif pct_b < 0.2:
        reversion_score += 5 * (1 + w_reversion * 0.3)
        trend_score += 2
        reversion_reasons.append(f'BB偏低({pct_b:.2f})')
    elif pct_b > 1:
        reversion_score -= 10 * (1 + w_reversion * 0.5)
        trend_score -= 3
        reversion_reasons.append('触及布林上轨')
    vol5 = volume.rolling(5, min_periods=1).mean()
    vol20 = volume.rolling(20, min_periods=1).mean()
    vol_ratio = (vol5 / vol20.replace(0, np.nan)).iloc[-1]
    if not np.isfinite(vol_ratio):
        raise InputUnavailable('technical: undefined volume ratio')
    details['vol_short_term'] = round(vol_ratio, 2)
    if vol_ratio > 1.8:
        trend_score += 10 * (1 + w_trend * 0.4)
        reversion_score += 5 * w_reversion
        trend_reasons.append(f'明显放量({vol_ratio:.1f}x)')
    elif vol_ratio > 1.2:
        trend_score += 5 * (1 + w_trend * 0.3)
        reversion_score += 3 * w_reversion
        trend_reasons.append(f'温和放量({vol_ratio:.1f}x)')
    elif vol_ratio < 0.5:
        reversion_score += 8 * (1 + w_reversion * 0.5)
        trend_score -= 8 * w_trend
        reversion_reasons.append(f'极度缩量({vol_ratio:.1f}x)')
    kdj = indicators.calculate_kdj(high, low, close)
    k, d, j = (kdj['k'].iloc[-1], kdj['d'].iloc[-1], kdj['j'].iloc[-1])
    if j < 20 and k > d and (kdj['k'].iloc[-2] <= kdj['d'].iloc[-2]):
        reversion_score += 15 * (1 + w_reversion * 0.5)
        trend_score += 8 * w_trend
        reversion_reasons.append(f'KDJ超卖金叉(J={j:.0f})')
    adx_df = indicators.calculate_adx(high, low, close)
    adx_val = adx_df['adx'].iloc[-1]
    details['adx'] = round(adx_val, 1)
    if adx_val > 25:
        trend_score += 10 * (1 + w_trend * 0.5)
        reversion_score += 3
        trend_reasons.append('ADX趋势明确')
    elif adx_val < 15:
        trend_score -= 5
        reversion_score += 5 * w_reversion
        trend_reasons.append('ADX无趋势')
    obv = indicators.calculate_obv(close, volume)
    lookback = 20
    if len(close) >= lookback:
        price_is_low = close.iloc[-1] == close.iloc[-lookback:].min()
        obv_not_low = obv.iloc[-1] > obv.iloc[-lookback:].min()
        if price_is_low and obv_not_low:
            reversion_score += 15 * (1 + w_reversion * 0.4)
            trend_score += 5
            reversion_reasons.append('OBV底背离')
    cci = indicators.calculate_cci(high, low, close)
    if len(cci) >= 2 and cci.iloc[-2] < -100 and (cci.iloc[-1] >= -100):
        reversion_score += 10 * (1 + w_reversion * 0.4)
        trend_score += 5
        reversion_reasons.append('CCI超卖回升')
    atr = indicators.calculate_atr(high, low, close)
    details['atr'] = round(atr.iloc[-1], 3)
    details['stop_loss'] = round(close.iloc[-1] - 2 * atr.iloc[-1], 2)
    if len(close) >= 200:
        ma200 = close.rolling(200).mean()
        price_to_ma = (close.iloc[-1] / ma200.iloc[-1] - 1) * 100
        details['price_to_ma200'] = round(price_to_ma, 2)
        if price_to_ma > 20:
            trend_score -= 10 * w_trend
            reversion_score -= 5
            trend_reasons.append(f'年线上方偏离过远({price_to_ma:+.0f}%)')
        elif price_to_ma > 5:
            trend_score += 5 * (1 + w_trend * 0.3)
            reversion_score += 3
            trend_reasons.append(f'站稳年线上方({price_to_ma:+.0f}%)')
        elif price_to_ma < -20:
            reversion_score += 8 * (1 + w_reversion * 0.4)
            trend_score -= 10 * w_trend
            reversion_reasons.append(f'严重超跌年线下方({price_to_ma:+.0f}%)')
        elif price_to_ma < 0:
            trend_score -= 5
            reversion_score -= 5
            trend_reasons.append(f'跌破年线({price_to_ma:+.0f}%)')
    window = 20
    if len(close) >= window:
        recent_high = high.tail(window).values
        recent_low = low.tail(window).values
        s1 = round(float(min(recent_low)), 2)
        r1 = round(float(max(recent_high)), 2)
        current = close.iloc[-1]
        atr_val = details['atr']
        safe_atr = max(atr_val, current * 0.015)
        if profile_type in ('trending', 'strong'):
            entry = round(max(s1, current * 0.985), 2)
            stop = round(current - 2.5 * safe_atr, 2)
            target = round(current + 5.0 * safe_atr, 2)
        elif profile_type == 'breakout':
            entry = round(r1 * 1.005, 2)
            stop = round(r1 * 0.97, 2)
            target = round(entry + 3.0 * safe_atr, 2)
        elif profile_type == 'reversion':
            entry = round(s1 * 1.01, 2)
            stop = round(s1 * 0.98, 2)
            target = round(r1 * 0.95, 2)
        else:
            entry = round(current * 0.99, 2)
            stop = round(current - 2.0 * safe_atr, 2)
            target = round(current + 3.0 * safe_atr, 2)
        if stop >= entry:
            stop = round(entry * 0.95, 2)
        if target <= entry:
            target = round(entry * 1.1, 2)
        details['support_1'] = s1
        details['resistance_1'] = r1
        details['entry_price'] = entry
        details['stop_loss'] = stop
        details['target_price'] = target
        risk = abs(entry - stop)
        reward = abs(target - entry)
        details['rr_ratio'] = round(reward / (risk + 1e-09), 2)
        if abs(current - s1) / s1 < 0.02:
            reversion_score += 5 * (1 + w_reversion * 0.3)
            reversion_reasons.append(f'接近支撑位({s1})')
        elif abs(current - r1) / r1 < 0.02:
            reversion_score -= 5
            trend_reasons.append(f'接近压力位({r1})')
    ma5_arr = close.rolling(5).mean()
    trend_days = 0
    for i in range(min(20, len(ma5_arr) - 1)):
        if ma5_arr.iloc[-(i + 1)] > ma5_arr.iloc[-(i + 2)]:
            trend_days += 1
        else:
            break
    details['trend_days'] = trend_days
    if trend_days >= 5 and w_trend > 0.5:
        trend_score += 10 * (1 + w_trend * 0.3)
        trend_reasons.append(f'持续上涨{trend_days}天')
    trend_score = max(0, min(100, trend_score))
    reversion_score = max(0, min(100, reversion_score))
    final_score = trend_score * w_trend + reversion_score * w_reversion
    final_score = max(0, min(100, round(final_score, 1)))
    profile_map = {'trending': '趋势型主导', 'strong': '强势股主导', 'breakout': '突破型主导', 'reversion': '回归型主导', 'mixed': '混合型均衡'}
    dominant = profile_map.get(profile_type, '混合型均衡')
    details['signal_dominant'] = dominant
    if dominant in ('趋势型主导', '强势股主导', '突破型主导'):
        primary_reasons = trend_reasons if trend_reasons else reversion_reasons[:2]
    elif dominant == '回归型主导':
        primary_reasons = reversion_reasons if reversion_reasons else trend_reasons[:2]
    else:
        primary_reasons = (trend_reasons[:1] if trend_reasons else []) + (reversion_reasons[:1] if reversion_reasons else [])
    details['trend_score_raw'] = round(trend_score, 1)
    details['reversion_score_raw'] = round(reversion_score, 1)
    details['final_score'] = final_score
    reason_str = ' | '.join(primary_reasons) if primary_reasons else '技术面中性'
    return (final_score, reason_str, details)

def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))

def estimate_components_from_context(profile_type: str, pct_change: float, vol_ratio: float, adx: Optional[float]=None) -> Dict[str, float]:
    """Estimate FutureUpScore components from lightweight funnel context."""
    profile = (profile_type or 'mixed').lower()
    sector_map = {'trending': 95.0, 'strong': 88.0, 'breakout': 82.0, 'mixed': 62.0, 'reversion': 55.0}
    tech_map = {'trending': 78.0, 'strong': 74.0, 'breakout': 70.0, 'mixed': 65.0, 'reversion': 60.0}
    sector_strength = sector_map.get(profile, 60.0)
    tech_timing = tech_map.get(profile, 65.0)
    money_strength = _clip(50.0 + (vol_ratio - 1.0) * 20.0 + pct_change * 2.0, 0.0, 100.0)
    risk_penalty = 0.0
    if pct_change >= 9.0:
        risk_penalty += 20.0
    elif pct_change >= 7.0:
        risk_penalty += 12.0
    elif pct_change <= -5.0:
        risk_penalty += 8.0
    if vol_ratio < 0.7:
        risk_penalty += 10.0
    elif vol_ratio > 3.0:
        risk_penalty += 8.0
    if adx is not None and adx < 15:
        risk_penalty += 5.0
    return {'sector_strength': round(_clip(sector_strength, 0.0, 100.0), 2), 'money_strength': round(_clip(money_strength, 0.0, 100.0), 2), 'tech_timing': round(_clip(tech_timing, 0.0, 100.0), 2), 'risk_penalty': round(_clip(risk_penalty, 0.0, 40.0), 2)}

def compute_future_up_score(xgb_score: float, sector_strength: float, money_strength: float, tech_timing: float, risk_penalty: float, weights: Optional[Dict[str, float]]=None) -> Dict[str, float]:
    """Unified FutureUpScore in [0,100]."""
    w = {'p_xgb': 0.45, 'sector_strength': 0.2, 'money_strength': 0.2, 'tech_timing': 0.15}
    if weights:
        w.update(weights)
    p_xgb = _clip(xgb_score, 0.0, 1.0) * 100.0
    sector_strength = _clip(sector_strength, 0.0, 100.0)
    money_strength = _clip(money_strength, 0.0, 100.0)
    tech_timing = _clip(tech_timing, 0.0, 100.0)
    risk_penalty = _clip(risk_penalty, 0.0, 40.0)
    score = p_xgb * w['p_xgb'] + sector_strength * w['sector_strength'] + money_strength * w['money_strength'] + tech_timing * w['tech_timing'] - risk_penalty
    score = _clip(score, 0.0, 100.0)
    return {'future_up_score': round(score, 2), 'p_xgb': round(p_xgb, 2), 'sector_strength': round(sector_strength, 2), 'money_strength': round(money_strength, 2), 'tech_timing': round(tech_timing, 2), 'risk_penalty': round(risk_penalty, 2)}

def macro_score(cycle_sector: str | None, market: MarketInput, rules: dict[str, Any],
                industry: str | None = None) -> tuple[float, str]:
    """MacroScanner.score_stock using the mapped industry cycle, not the flow board."""
    cycle = rules['cycle_sectors'][market.phase]
    if cycle_sector and cycle_sector in cycle['sectors']:
        suffix = f'（行业={industry}）' if industry else ''
        return (80.0, f"符合{cycle['style']}方向{suffix}")
    label = industry or cycle_sector or '未映射'
    return (40.0, f'不在当前周期目标板块（行业={label}）')

def sector_score(facts: SectorInput) -> tuple[float, str]:
    """Source real-board-flow branch: 30% stock flow + 70% board flow."""
    score = round(facts.stock_flow_score * 0.3 + facts.board_flow_score * 0.7, 1)
    return (score, f'板块净流入={facts.board_net_inflow_yi:.2f}亿;占比={facts.board_net_ratio_pct:.2f}%')

def fundamental_score(facts: FundamentalInput, amount_yi: float) -> tuple[float, str]:
    """Source growth/health/liquidity/northbound rules; valuation remains shadow.

    Analyst and incentive bonuses are disabled in the frozen source rules.
    Missing facts are rejected by the input contract before this function runs.
    """
    score = 50.0
    reasons = ['valuation_pepb_v1:shadow_no_bonus']
    for value, high, low, positive in ((facts.revenue_growth_pct, 20, -10, 10), (facts.profit_growth_pct, 15, -20, 8)):
        if value > high:
            score += positive
        elif value > 0:
            score += 3
        elif value < low:
            score -= 10
    if facts.roe_pct > 12:
        score += 8
    elif facts.roe_pct > 6:
        score += 3
    elif facts.roe_pct < 0:
        score -= 10
    if facts.debt_ratio_pct > 80:
        score -= 10
    elif facts.debt_ratio_pct > 50:
        score -= 5
    if amount_yi >= 5:
        score += 10
    elif amount_yi >= 1:
        score += 5
    elif amount_yi < 0.3:
        score -= 15
    north = facts.northbound_ratio_pct
    if north > 1:
        score += 10
    elif north > 0.3:
        score += 5
    elif north > 0:
        score += 2
    elif north < -0.3:
        score -= 8
    elif north < 0:
        score -= 4
    reasons.extend([f'revenue_growth={facts.revenue_growth_pct}', f'profit_growth={facts.profit_growth_pct}', f'roe={facts.roe_pct}', f'debt_ratio={facts.debt_ratio_pct}', f'northbound={north}'])
    return (max(0.0, min(100.0, score)), ' | '.join(reasons))

def market_risk(market: MarketInput, parameters: Any) -> tuple[str, float, float]:
    """Source live FG/MA20 severity combination, requiring both observations."""
    fg = market.fear_greed_index
    zone = 'extreme_fear' if fg <= 20 else 'high_fear' if fg <= 40 else 'normal' if fg <= 60 else 'low_greed' if fg <= 80 else 'extreme_greed'
    level, penalty = parameters.rules['fg_risk_map'][zone]
    p = parameters.resolved
    deviation = (market.index_close / market.index_ma20 - 1) * 100
    if deviation < p['danger_threshold']:
        ma_level, ma_penalty = ('danger', p['danger_penalty'])
    elif deviation < p['warning_threshold']:
        ma_level, ma_penalty = ('warning', p['warning_penalty'])
    else:
        ma_level, ma_penalty = ('normal', 0)
    order = {'danger': 0, 'warning': 1, 'normal': 2}
    if order[ma_level] < order[level]:
        level, penalty = (ma_level, ma_penalty)
    return (level, float(penalty), deviation)

class RuleCore:
    """Pure source decision formulas bound to an explicit frozen parameter snapshot."""

    def __init__(self, parameters: Any):
        self.__dict__.update(parameters.resolved)
        self.RISK_WEIGHTS = parameters.rules['risk_weights']
        self.RISK_LAYER_THRESHOLDS = parameters.rules['risk_layer_thresholds']
        self._base_weights = dict(self.weights)
        self._base_thresholds = {'macro': self.layer_macro, 'sector': self.layer_sector, 'fund': self.layer_fund, 'tech': self.layer_tech}

    def _effective_weights(self, risk_level: str) -> Dict[str, float]:
        """根据大盘风控等级返回对应的动态权重"""
        w = self.RISK_WEIGHTS.get(risk_level, self.RISK_WEIGHTS['normal'])
        base = self._base_weights
        result = {}
        for k in base:
            result[k] = w[k]
        return result

    def _effective_layer_thresholds(self, risk_level: str) -> Dict[str, float]:
        """根据大盘风控等级返回提高后的各层最低门槛"""
        lt = self._normalize_layer_threshold_keys(self.RISK_LAYER_THRESHOLDS.get(risk_level, self.RISK_LAYER_THRESHOLDS['normal']))
        base = self._normalize_layer_threshold_keys(self._base_thresholds)
        aliases = {'fundamental': 'fund', 'technical': 'tech', 'fund': 'fundamental', 'tech': 'technical'}
        result: Dict[str, float] = {}
        for key, base_value in base.items():
            threshold_value = lt.get(key, lt.get(aliases.get(key, ''), base_value))
            result[key] = max(float(base_value), float(threshold_value))
        return self._normalize_layer_threshold_keys(result)

    @staticmethod
    def _normalize_layer_threshold_keys(values: Dict[str, float]) -> Dict[str, float]:
        """Keep legacy fund/tech and canonical fundamental/technical layer keys in sync."""
        result = dict(values or {})
        if 'fundamental' not in result and 'fund' in result:
            result['fundamental'] = result['fund']
        if 'fund' not in result and 'fundamental' in result:
            result['fund'] = result['fundamental']
        if 'technical' not in result and 'tech' in result:
            result['technical'] = result['tech']
        if 'tech' not in result and 'technical' in result:
            result['tech'] = result['technical']
        return result

    def _derive_profile_bucket(self, profile_type: str, sector: str, macro_info: Dict) -> str:
        profile = str(profile_type or 'mixed').lower()
        defensive_sectors = {'银行', '公用事业', '食品饮料', '医药生物', '交通运输'}
        if sector in defensive_sectors:
            return 'defensive'
        if '防御' in str(macro_info.get('style', '')) and sector in set(macro_info.get('target_sectors', [])):
            return 'defensive'
        if profile in ('trending', 'strong'):
            return 'trend'
        if profile == 'breakout':
            return 'breakout'
        if profile == 'reversion':
            return 'reversion'
        return 'balanced'

    def _profile_weight_overrides(self, profile_bucket: str) -> Dict[str, float]:
        profile_weights = {'trend': {'macro': 0.27, 'sector': 0.26, 'fundamental': 0.18, 'technical': 0.29}, 'breakout': {'macro': 0.24, 'sector': 0.28, 'fundamental': 0.15, 'technical': 0.33}, 'reversion': {'macro': 0.29, 'sector': 0.22, 'fundamental': 0.24, 'technical': 0.25}, 'defensive': {'macro': 0.33, 'sector': 0.18, 'fundamental': 0.31, 'technical': 0.18}, 'balanced': {'macro': 0.3, 'sector': 0.25, 'fundamental': 0.25, 'technical': 0.2}}
        return dict(profile_weights.get(profile_bucket, profile_weights['balanced']))

    def _profile_layer_thresholds(self, base: Dict[str, float], profile_bucket: str) -> Dict[str, float]:
        adjusted = self._normalize_layer_threshold_keys(base)
        if profile_bucket == 'trend':
            adjusted['tech'] = max(40.0, adjusted['tech'] - 5.0)
            adjusted['fund'] = adjusted['fund'] - 3.0
        elif profile_bucket == 'breakout':
            adjusted['tech'] = max(42.0, adjusted['tech'] - 3.0)
            adjusted['sector'] = max(45.0, adjusted['sector'] - 2.0)
            adjusted['fund'] = adjusted['fund'] - 5.0
        elif profile_bucket == 'defensive':
            adjusted['fund'] = adjusted['fund'] + 6.0
            adjusted['tech'] = adjusted['tech'] + 4.0
        elif profile_bucket == 'reversion':
            adjusted['tech'] = adjusted['tech'] - 2.0
            adjusted['fund'] = adjusted['fund'] + 2.0
        return self._normalize_layer_threshold_keys(adjusted)

    def _market_regime_for_routing(self, risk_level: str, pct_vs_ma20: float) -> str:
        if risk_level == 'danger' or pct_vs_ma20 <= -3:
            return 'range'
        if risk_level == 'warning':
            return 'neutral'
        if pct_vs_ma20 >= 1.5:
            return 'trend'
        return 'neutral'

    def _calc_liquidity_penalty(self, *, amount_yi: float, amount_floor_yi: float, vol_ratio: float, net_inflow_yi: float) -> Tuple[float, List[str]]:
        penalty = 0.0
        reasons: List[str] = []
        if amount_floor_yi > 0 and amount_yi < amount_floor_yi:
            gap_ratio = min(1.0, (amount_floor_yi - amount_yi) / amount_floor_yi)
            penalty += self.liq_amount_penalty_max * gap_ratio
            reasons.append(f'liquidity_amount={amount_yi:.2f}<{amount_floor_yi:.2f}')
        if self.liq_min_vol_ratio > 0 and vol_ratio < self.liq_min_vol_ratio:
            gap_ratio = min(1.0, (self.liq_min_vol_ratio - vol_ratio) / max(self.liq_min_vol_ratio, 1e-06))
            penalty += self.liq_volume_penalty_max * gap_ratio
            reasons.append(f'liquidity_vol={vol_ratio:.2f}<{self.liq_min_vol_ratio:.2f}')
        if net_inflow_yi < self.liq_min_net_inflow_yi:
            gap = min(1.0, abs(net_inflow_yi - self.liq_min_net_inflow_yi) / max(abs(self.liq_min_net_inflow_yi) + 1.0, 1.0))
            penalty += self.liq_flow_penalty_max * gap
            reasons.append(f'liquidity_flow={net_inflow_yi:.2f}<{self.liq_min_net_inflow_yi:.2f}')
        return (round(penalty, 2), reasons)

    def _calc_liquidity_score(self, *, amount_yi: float, amount_floor_yi: float, vol_ratio: float, liquidity_penalty: float) -> float:
        amount_ratio = min(1.6, max(0.0, amount_yi) / max(amount_floor_yi, 1e-06))
        vol_component = min(1.3, max(0.0, vol_ratio) / max(self.liq_min_vol_ratio, 1e-06))
        penalty_drag = min(45.0, max(0.0, liquidity_penalty) * 4.0)
        return self._clip_score(42.0 + amount_ratio * 28.0 + vol_component * 20.0 - penalty_drag)

    def _calc_potential_score(self, *, sector_score: float, future_up_score: float, fundamental_score: float, money_strength: float, liquidity_score: float, pct_change: float=0.0, risk_penalty: float=0.0) -> Tuple[float, Dict[str, Any]]:
        weights = getattr(self, 'potential_weights', {}) or {}
        components = {'sector': self._clip_score(sector_score), 'future_up': self._clip_score(future_up_score), 'fundamental': self._clip_score(fundamental_score), 'money_strength': self._clip_score(money_strength), 'liquidity': self._clip_score(liquidity_score)}
        raw_score = sum((float(components[key]) * float(weights.get(key, 0.0) or 0.0) for key in components))
        chase_penalty = min(8.0, max(0.0, float(pct_change or 0.0) - 6.0) * 1.4)
        risk_drag = min(8.0, max(0.0, float(risk_penalty or 0.0)) * 0.5)
        score = self._clip_score(raw_score - chase_penalty - risk_drag)
        components['chase_penalty'] = round(chase_penalty, 2)
        components['risk_penalty'] = round(risk_drag, 2)
        components['weights'] = {key: round(float(value), 4) for key, value in weights.items()}
        return (score, components)

    def _potential_watch_gate(self, *, potential_score: float, sector_score: float, fundamental_score: float, future_up_score: float, liquidity_score: float, technical_score: float=50.0) -> Tuple[bool, List[str]]:
        reasons: List[str] = []
        if not getattr(self, 'potential_score_enable', True):
            return (False, ['potential_disabled'])
        if potential_score < self.potential_watch_threshold:
            reasons.append(f'potential_score={potential_score:.1f}<{self.potential_watch_threshold:.1f}')
        if sector_score < self.potential_min_sector_score:
            reasons.append(f'sector={sector_score:.1f}<{self.potential_min_sector_score:.1f}')
        if fundamental_score < self.potential_min_fundamental_score:
            reasons.append(f'fundamental={fundamental_score:.1f}<{self.potential_min_fundamental_score:.1f}')
        if future_up_score < self.potential_min_future_up_score:
            reasons.append(f'future_up={future_up_score:.1f}<{self.potential_min_future_up_score:.1f}')
        if technical_score < self.potential_min_technical_score:
            reasons.append(f'technical={technical_score:.1f}<{self.potential_min_technical_score:.1f}')
        if liquidity_score < self.potential_min_liquidity_score:
            reasons.append(f'liquidity={liquidity_score:.1f}<{self.potential_min_liquidity_score:.1f}')
        return (not reasons, reasons)

    def _calc_sector_gate_adjustment(self, sector: str, allowed_sectors: Optional[set], gate_active: bool) -> Tuple[float, List[str]]:
        if not self.sector_gate_enable or not gate_active or (not allowed_sectors):
            return (0.0, [])
        if sector in allowed_sectors:
            if self.sector_gate_mode == GateMode.SOFT.value:
                return (-float(self.sector_gate_bonus or 0.0), [f'sector_focus={sector}'])
            return (0.0, [f'sector_focus={sector}'])
        if self.sector_gate_mode == GateMode.SOFT.value:
            return (float(self.sector_gate_penalty or 0.0), [f"sector_outside={sector or 'unknown'}"])
        return (0.0, [])

    @staticmethod
    def _clip_score(value: float) -> float:
        return round(float(max(0.0, min(100.0, value))), 2)

    def _calc_execution_score(self, *, amount_yi: float, amount_floor_yi: float, vol_ratio: float, pct_change: float, liquidity_penalty: float, sector_gate_penalty: float, chase_penalty_multiplier: float=1.0) -> float:
        amount_boost = 0.0
        if amount_floor_yi > 0:
            amount_boost = min(18.0, max(0.0, amount_yi / amount_floor_yi - 1.0) * 12.0)
        vol_boost = min(10.0, max(0.0, vol_ratio - 1.0) * 6.0)
        chase_penalty = min(12.0, max(0.0, pct_change - 6.0) * 1.8) * chase_penalty_multiplier
        score = 58.0 + amount_boost + vol_boost - liquidity_penalty * 4.0 - sector_gate_penalty * 1.5 - chase_penalty
        return self._clip_score(score)

    def _decide_signal(self, *, total_score: float, effective_buy_score: float, effective_watch_score: float, hard_buy_gate_ok: bool, hard_watch_gate_ok: bool, buy_rescue_ready: bool, watch_rescue_ready: bool, sector_buy_blocked: bool, special_sell: bool, potential_score: float=0.0, potential_watch_gate_ok: bool=False, potential_watch_threshold: Optional[float]=None) -> Tuple[str, str]:
        if special_sell:
            return (FunnelSignal.SKIP.value, 'special_strategy_sell')
        if sector_buy_blocked and hard_watch_gate_ok and (total_score >= effective_watch_score):
            return (FunnelSignal.WATCH.value, 'sector_watch_only')
        buy_threshold = effective_buy_score
        watch_threshold = effective_watch_score
        if buy_rescue_ready and hard_buy_gate_ok:
            buy_threshold = max(effective_watch_score, effective_buy_score - 4.0)
        if watch_rescue_ready and hard_watch_gate_ok:
            watch_threshold = max(40.0, effective_watch_score - 3.0)
        if hard_buy_gate_ok and total_score >= buy_threshold:
            return (FunnelSignal.BUY.value, 'buy_eligible')
        if potential_watch_gate_ok and potential_score >= float(potential_watch_threshold or self.potential_watch_threshold):
            return (FunnelSignal.WATCH.value, 'watch_potential')
        if hard_watch_gate_ok and total_score >= watch_threshold:
            return (FunnelSignal.WATCH.value, 'watch_eligible')
        return (FunnelSignal.SKIP.value, 'score_or_gate_reject')
