from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
import pandas as pd

from app.core.logging import get_logger
from app.indicators.engine import adx, atr, bollinger, ema, macd, relative_volume, rsi, sma, stochastic, vwap

logger = get_logger(__name__)


@dataclass(slots=True)
class StrategyCandidate:
    strategy: str
    strategy_slug: str
    direction: str
    entry_price: float
    stop_loss: float | None
    take_profit: float | None
    risk_reward: float | None
    confidence: float
    evidence_score: float
    reasons: list[str] = field(default_factory=list)
    indicators: dict[str, Any] = field(default_factory=dict)
    conditions_met: int = 0
    conditions_total: int = 0


def _last(series: pd.Series, offset: int = 0) -> float | None:
    try:
        value = float(series.iloc[-1 - offset])
    except Exception:
        return None
    return value if math.isfinite(value) else None


def _snapshot(df: pd.DataFrame) -> dict[str, Any]:
    close = df["close"].astype(float)
    macd_df = macd(close)
    atr_series = atr(df, 14)
    adx_df = adx(df)
    stoch = stochastic(df)
    level = {
        "close": _last(close),
        "ema20": _last(ema(close, 20)),
        "ema50": _last(ema(close, 50)),
        "sma20": _last(sma(close, 20)),
        "rsi": _last(rsi(close, 14)),
        "macd": _last(macd_df["macd"]),
        "macd_signal": _last(macd_df["signal"]),
        "macd_hist": _last(macd_df["histogram"]),
        "atr": _last(atr_series),
        "adx": _last(adx_df["adx"]),
        "stoch_k": _last(stoch["k"]),
        "stoch_d": _last(stoch["d"]),
        "rvol": relative_volume(df),
        "vwap": _last(vwap(df, 20)),
    }
    bands = bollinger(close)
    level["bb_upper"] = _last(bands["upper"])
    level["bb_middle"] = _last(bands["middle"])
    level["bb_lower"] = _last(bands["lower"])
    return {key: (round(value, 4) if isinstance(value, float) else value) for key, value in level.items()}


def _confidence(met: int, total: int, conflicts: int = 0) -> float:
    raw = 0.42 + 0.09 * met - 0.12 * conflicts
    return round(max(0.15, min(0.88, raw)), 3)


def _levels(direction: str, price: float, atr_value: float | None, rr: float = 2.0) -> tuple[float, float, float]:
    atr_safe = atr_value if atr_value and atr_value > 0 else max(price * 0.015, 1e-6)
    distance = max(atr_safe * 1.5, price * 0.003)
    if direction == "BUY":
        stop = max(0.0, price - distance)
        target = price + distance * rr
    else:
        stop = price + distance
        target = max(0.0, price - distance * rr)
    return round(stop, 4), round(target, 4), round(rr, 2)


def _candidate(
    slug: str,
    name: str,
    direction: str,
    df: pd.DataFrame,
    met: int,
    total: int,
    reasons: list[str],
    rr: float = 2.0,
    conflicts: int = 0,
) -> StrategyCandidate | None:
    snap = _snapshot(df)
    price = snap["close"]
    if price is None or price <= 0:
        return None
    stop, target, risk_reward = _levels(direction, price, snap.get("atr"), rr)
    return StrategyCandidate(
        strategy=name,
        strategy_slug=slug,
        direction=direction,
        entry_price=round(price, 4),
        stop_loss=stop,
        take_profit=target,
        risk_reward=risk_reward,
        confidence=_confidence(met, total, conflicts),
        evidence_score=round(met / max(total, 1), 3),
        reasons=reasons,
        indicators=snap,
        conditions_met=met,
        conditions_total=total,
    )


def ema_crossover(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    fast_period = int(params.get("fast", 20))
    slow_period = int(params.get("slow", 50))
    if len(df) < slow_period + 2:
        return None
    close = df["close"].astype(float)
    fast = ema(close, fast_period)
    slow = ema(close, slow_period)
    f_now, f_prev = _last(fast), _last(fast, 1)
    s_now, s_prev = _last(slow), _last(slow, 1)
    if None in (f_now, f_prev, s_now, s_prev):
        return None
    cross_up = f_prev <= s_prev and f_now > s_now
    cross_down = f_prev >= s_prev and f_now < s_now
    if not cross_up and not cross_down:
        return None
    direction = "BUY" if cross_up else "SELL"
    reasons = [f"EMA{fast_period} crossed {'above' if cross_up else 'below'} EMA{slow_period}"]
    met, total = 1, 3
    price = _last(close)
    if price and ((cross_up and price > s_now) or (cross_down and price < s_now)):
        met += 1
        reasons.append("Price is above the slow EMA" if cross_up else "Price is below the slow EMA")
    if cross_up and (f_now - s_now) / s_now > 0.001:
        met += 1
        reasons.append("Crossover separation is expanding")
    if cross_down and (s_now - f_now) / s_now > 0.001:
        met += 1
        reasons.append("Bearish separation is expanding")
    return _candidate("ema-crossover", "EMA Crossover", direction, df, met, total, reasons, float(params.get("rr", 2)))


def rsi_reversal(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    period = int(params.get("period", 14))
    oversold = float(params.get("oversold", 30))
    overbought = float(params.get("overbought", 70))
    if len(df) < period + 3:
        return None
    series = rsi(df["close"].astype(float), period)
    now, prev = _last(series), _last(series, 1)
    if now is None or prev is None:
        return None
    if prev <= oversold < now:
        reasons = [f"RSI recovered above oversold ({round(prev, 2)} -> {round(now, 2)})"]
        met, total = 2, 3
        if now < 45:
            met += 1
            reasons.append("Momentum remains in a recovery zone")
        return _candidate("rsi-reversal", "RSI Reversal", "BUY", df, met, total, reasons, float(params.get("rr", 2)))
    if prev >= overbought > now:
        reasons = [f"RSI rolled over below overbought ({round(prev, 2)} -> {round(now, 2)})"]
        met, total = 2, 3
        if now > 55:
            met += 1
            reasons.append("Momentum remains in a distribution zone")
        return _candidate("rsi-reversal", "RSI Reversal", "SELL", df, met, total, reasons, float(params.get("rr", 2)))
    return None


def macd_momentum(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    if len(df) < 40:
        return None
    close = df["close"].astype(float)
    macd_df = macd(close, int(params.get("fast", 12)), int(params.get("slow", 26)), int(params.get("signal", 9)))
    hist_now, hist_prev = _last(macd_df["histogram"]), _last(macd_df["histogram"], 1)
    if hist_now is None or hist_prev is None:
        return None
    if hist_prev <= 0 < hist_now:
        reasons = ["MACD histogram crossed into positive territory"]
        met, total = 1, 3
        if _last(macd_df["macd"]) and _last(macd_df["signal"]) and _last(macd_df["macd"]) > _last(macd_df["signal"]):
            met += 1
            reasons.append("MACD line is above its signal line")
        if _last(close) and _last(ema(close, 50)) and _last(close) > _last(ema(close, 50)):
            met += 1
            reasons.append("Price is above the 50 EMA")
        return _candidate("macd-momentum", "MACD Momentum", "BUY", df, met, total, reasons, float(params.get("rr", 2)))
    if hist_prev >= 0 > hist_now:
        reasons = ["MACD histogram crossed into negative territory"]
        met, total = 1, 3
        if _last(macd_df["macd"]) and _last(macd_df["signal"]) and _last(macd_df["macd"]) < _last(macd_df["signal"]):
            met += 1
            reasons.append("MACD line is below its signal line")
        if _last(close) and _last(ema(close, 50)) and _last(close) < _last(ema(close, 50)):
            met += 1
            reasons.append("Price is below the 50 EMA")
        return _candidate("macd-momentum", "MACD Momentum", "SELL", df, met, total, reasons, float(params.get("rr", 2)))
    return None


def bollinger_reversal(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    period = int(params.get("period", 20))
    std = float(params.get("std", 2.0))
    if len(df) < period + 3:
        return None
    close = df["close"].astype(float)
    bands = bollinger(close, period, std)
    now, prev = _last(close), _last(close, 1)
    lower, upper = _last(bands["lower"]), _last(bands["upper"])
    if None in (now, prev, lower, upper):
        return None
    if prev < lower and now >= lower:
        reasons = ["Close reclaimed the lower Bollinger Band"]
        met, total = 2, 3
        if _last(rsi(close, 14)) is not None and _last(rsi(close, 14)) < 45:
            met += 1
            reasons.append("RSI confirms an oversold recovery")
        return _candidate("bollinger-mean-reversion", "Bollinger Mean Reversion", "BUY", df, met, total, reasons, float(params.get("rr", 2)))
    if prev > upper and now <= upper:
        reasons = ["Close fell back inside the upper Bollinger Band"]
        met, total = 2, 3
        if _last(rsi(close, 14)) is not None and _last(rsi(close, 14)) > 55:
            met += 1
            reasons.append("RSI confirms an overbought rejection")
        return _candidate("bollinger-mean-reversion", "Bollinger Mean Reversion", "SELL", df, met, total, reasons, float(params.get("rr", 2)))
    return None


def breakout_confirmation(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    lookback = int(params.get("lookback", 20))
    if len(df) < lookback + 3:
        return None
    close = df["close"].astype(float)
    prior_high = float(df["high"].iloc[-lookback - 1 : -1].max())
    prior_low = float(df["low"].iloc[-lookback - 1 : -1].min())
    now = _last(close)
    if now is None:
        return None
    atr_value = _last(atr(df, 14)) or 0
    if now > prior_high + atr_value * 0.05:
        reasons = [f"Close broke the {lookback}-bar high ({round(prior_high, 4)})"]
        met, total = 2, 3
        if (relative_volume(df) or 0) >= 1.2:
            met += 1
            reasons.append("Volume expanded on the breakout")
        return _candidate("breakout-confirmation", "Breakout Confirmation", "BUY", df, met, total, reasons, float(params.get("rr", 2)))
    if now < prior_low - atr_value * 0.05:
        reasons = [f"Close broke the {lookback}-bar low ({round(prior_low, 4)})"]
        met, total = 2, 3
        if (relative_volume(df) or 0) >= 1.2:
            met += 1
            reasons.append("Volume expanded on the breakdown")
        return _candidate("breakout-confirmation", "Breakout Confirmation", "SELL", df, met, total, reasons, float(params.get("rr", 2)))
    return None


def trend_following(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    if len(df) < 60:
        return None
    close = df["close"].astype(float)
    ema20, ema50 = _last(ema(close, 20)), _last(ema(close, 50))
    adx_value = _last(adx(df)["adx"])
    price = _last(close)
    if None in (ema20, ema50, adx_value, price):
        return None
    if ema20 > ema50 and price > ema20 and adx_value >= float(params.get("adx_min", 20)):
        reasons = ["EMA20 above EMA50", "Price above EMA20", f"ADX {round(adx_value, 2)} confirms trend strength"]
        return _candidate("trend-following", "Trend Following", "BUY", df, 3, 3, reasons, float(params.get("rr", 2)))
    if ema20 < ema50 and price < ema20 and adx_value >= float(params.get("adx_min", 20)):
        reasons = ["EMA20 below EMA50", "Price below EMA20", f"ADX {round(adx_value, 2)} confirms trend strength"]
        return _candidate("trend-following", "Trend Following", "SELL", df, 3, 3, reasons, float(params.get("rr", 2)))
    return None


def pullback(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    if len(df) < 55:
        return None
    close = df["close"].astype(float)
    ema20, ema50 = _last(ema(close, 20)), _last(ema(close, 50))
    price = _last(close)
    if None in (ema20, ema50, price):
        return None
    distance = abs(price - ema20) / max(ema20, 1e-9)
    bullish_candle = float(df["close"].iloc[-1]) > float(df["open"].iloc[-1])
    if price > ema50 and distance < 0.012 and bullish_candle:
        reasons = ["Uptrend intact (price above EMA50)", "Price pulled back to EMA20", "Latest candle closed bullish"]
        return _candidate("pullback-strategy", "Pullback Strategy", "BUY", df, 3, 3, reasons, float(params.get("rr", 2)))
    bearish_candle = float(df["close"].iloc[-1]) < float(df["open"].iloc[-1])
    if price < ema50 and distance < 0.012 and bearish_candle:
        reasons = ["Downtrend intact (price below EMA50)", "Price retested EMA20 from below", "Latest candle closed bearish"]
        return _candidate("pullback-strategy", "Pullback Strategy", "SELL", df, 3, 3, reasons, float(params.get("rr", 2)))
    return None


def volume_breakout(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    lookback = int(params.get("lookback", 20))
    volume_mult = float(params.get("volume_mult", 1.5))
    if len(df) < lookback + 3:
        return None
    close = df["close"].astype(float)
    price = _last(close)
    prior_high = float(df["high"].iloc[-lookback - 1 : -1].max())
    prior_low = float(df["low"].iloc[-lookback - 1 : -1].min())
    rvol = relative_volume(df)
    if price is None or rvol is None:
        return None
    if price > prior_high and rvol >= volume_mult:
        reasons = [f"Breakout above {lookback}-bar high", f"Relative volume {rvol}x confirms participation"]
        return _candidate("volume-breakout", "Volume-Confirmed Breakout", "BUY", df, 3, 3, reasons, float(params.get("rr", 2)))
    if price < prior_low and rvol >= volume_mult:
        reasons = [f"Breakdown below {lookback}-bar low", f"Relative volume {rvol}x confirms participation"]
        return _candidate("volume-breakout", "Volume-Confirmed Breakout", "SELL", df, 3, 3, reasons, float(params.get("rr", 2)))
    return None


def multi_indicator(df: pd.DataFrame, params: dict[str, Any]) -> StrategyCandidate | None:
    if len(df) < 60:
        return None
    close = df["close"].astype(float)
    ema20, ema50 = _last(ema(close, 20)), _last(ema(close, 50))
    rsi_value = _last(rsi(close, 14))
    macd_df = macd(close)
    hist = _last(macd_df["histogram"])
    price = _last(close)
    rvol = relative_volume(df)
    if None in (ema20, ema50, rsi_value, hist, price):
        return None
    bull = ema20 > ema50 and rsi_value > float(params.get("rsi_min", 50)) and hist > 0 and price > ema20
    bear = ema20 < ema50 and rsi_value < 100 - float(params.get("rsi_min", 50)) and hist < 0 and price < ema20
    if bull:
        reasons = ["Trend (EMA20 > EMA50)", f"RSI {round(rsi_value, 2)} above 50", "MACD histogram positive", "Price above EMA20"]
        met = 4
        if rvol and rvol >= 1.3:
            met += 1
            reasons.append("Volume above average")
        return _candidate("multi-indicator", "Multi-Indicator Confirmation", "BUY", df, met, 5, reasons, float(params.get("rr", 2)))
    if bear:
        reasons = ["Trend (EMA20 < EMA50)", f"RSI {round(rsi_value, 2)} below 50", "MACD histogram negative", "Price below EMA20"]
        met = 4
        if rvol and rvol >= 1.3:
            met += 1
            reasons.append("Volume above average")
        return _candidate("multi-indicator", "Multi-Indicator Confirmation", "SELL", df, met, 5, reasons, float(params.get("rr", 2)))
    return None


STRATEGIES: dict[str, tuple[str, Callable[[pd.DataFrame, dict[str, Any]], StrategyCandidate | None]]] = {
    "ema-crossover": ("EMA Crossover", ema_crossover),
    "rsi-reversal": ("RSI Reversal", rsi_reversal),
    "macd-momentum": ("MACD Momentum", macd_momentum),
    "bollinger-mean-reversion": ("Bollinger Mean Reversion", bollinger_reversal),
    "breakout-confirmation": ("Breakout Confirmation", breakout_confirmation),
    "trend-following": ("Trend Following", trend_following),
    "pullback-strategy": ("Pullback Strategy", pullback),
    "volume-breakout": ("Volume-Confirmed Breakout", volume_breakout),
    "multi-indicator": ("Multi-Indicator Confirmation", multi_indicator),
}


def evaluate_strategy(
    slug: str, df: pd.DataFrame, params: dict[str, Any] | None = None
) -> StrategyCandidate | None:
    entry = STRATEGIES.get(slug)
    if entry is None or df is None or len(df) < 30:
        return None
    try:
        return entry[1](df, params or {})
    except Exception:
        logger.warning("Strategy %s could not be evaluated", slug, exc_info=True)
        return None


def evaluate_all(
    df: pd.DataFrame, strategies: list[tuple[str, dict[str, Any]]] | None = None
) -> list[StrategyCandidate]:
    if strategies is None:
        strategies = [(slug, {}) for slug in STRATEGIES]
    results: list[StrategyCandidate] = []
    for slug, params in strategies:
        candidate = evaluate_strategy(slug, df, params)
        if candidate is not None:
            results.append(candidate)
    return results


def aggregate_bias(candidates: list[StrategyCandidate]) -> dict[str, Any]:
    buy = sum(item.confidence for item in candidates if item.direction == "BUY")
    sell = sum(item.confidence for item in candidates if item.direction == "SELL")
    total = buy + sell
    bias = "bullish" if buy > sell else "bearish" if sell > buy else "neutral"
    return {
        "bias": bias,
        "buy_weight": round(buy, 3),
        "sell_weight": round(sell, 3),
        "agreement": round(max(buy, sell) / total, 3) if total else 0.0,
        "count": len(candidates),
    }
