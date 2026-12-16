from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd


def _clean(value: Any, digits: int = 4) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _series_points(timestamp: pd.Series, values: pd.Series, digits: int = 4) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for ts, value in zip(timestamp, values, strict=False):
        cleaned = _clean(value, digits)
        if cleaned is None:
            continue
        points.append({"time": pd.Timestamp(ts).isoformat(), "value": cleaned})
    return points


def sma(close: pd.Series, period: int = 20) -> pd.Series:
    return close.rolling(period, min_periods=period).mean()


def ema(close: pd.Series, period: int = 20) -> pd.Series:
    return close.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    result = 100 - (100 / (1 + rs))
    result = result.where(avg_loss != 0, 100)
    result = result.where(avg_gain != 0, 0)
    # No movement at all is neutral, not "oversold".
    return result.mask((avg_gain == 0) & (avg_loss == 0), 50.0)


def macd(
    close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> pd.DataFrame:
    fast_ema = close.ewm(span=fast, adjust=False, min_periods=fast).mean()
    slow_ema = close.ewm(span=slow, adjust=False, min_periods=slow).mean()
    line = fast_ema - slow_ema
    signal_line = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    histogram = line - signal_line
    return pd.DataFrame({"macd": line, "signal": signal_line, "histogram": histogram})


def bollinger(close: pd.Series, period: int = 20, std: float = 2.0) -> pd.DataFrame:
    middle = close.rolling(period, min_periods=period).mean()
    deviation = close.rolling(period, min_periods=period).std(ddof=0)
    upper = middle + std * deviation
    lower = middle - std * deviation
    width = (upper - lower) / middle.replace(0, np.nan)
    return pd.DataFrame(
        {"middle": middle, "upper": upper, "lower": lower, "width": width, "std": deviation}
    )


def true_range(df: pd.DataFrame) -> pd.Series:
    previous_close = df["close"].shift(1)
    ranges = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - previous_close).abs(),
            (df["low"] - previous_close).abs(),
        ],
        axis=1,
    )
    return ranges.max(axis=1)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def adx(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    up_move = df["high"].diff()
    down_move = -df["low"].diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr = true_range(df)
    atr_value = tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(
        alpha=1 / period, adjust=False, min_periods=period
    ).mean() / atr_value.replace(0, np.nan)
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(
        alpha=1 / period, adjust=False, min_periods=period
    ).mean() / atr_value.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx_value = dx.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    return pd.DataFrame({"adx": adx_value, "plus_di": plus_di, "minus_di": minus_di})


def stochastic(df: pd.DataFrame, k_period: int = 14, d_period: int = 3) -> pd.DataFrame:
    lowest = df["low"].rolling(k_period, min_periods=k_period).min()
    highest = df["high"].rolling(k_period, min_periods=k_period).max()
    percent_k = 100 * (df["close"] - lowest) / (highest - lowest).replace(0, np.nan)
    percent_d = percent_k.rolling(d_period, min_periods=d_period).mean()
    return pd.DataFrame({"k": percent_k, "d": percent_d})


def vwap(df: pd.DataFrame, period: int = 20) -> pd.Series:
    typical = (df["high"] + df["low"] + df["close"]) / 3
    value = typical * df["volume"]
    rolling_value = value.rolling(period, min_periods=1).sum()
    rolling_volume = df["volume"].rolling(period, min_periods=1).sum().replace(0, np.nan)
    return rolling_value / rolling_volume


def fibonacci_levels(df: pd.DataFrame, lookback: int = 120) -> dict[str, Any]:
    window = df.tail(max(lookback, 20))
    high = float(window["high"].max())
    low = float(window["low"].min())
    diff = high - low
    levels = {
        "0.0": high,
        "23.6": high - diff * 0.236,
        "38.2": high - diff * 0.382,
        "50.0": high - diff * 0.5,
        "61.8": high - diff * 0.618,
        "78.6": high - diff * 0.786,
        "100.0": low,
    }
    return {
        "high": _clean(high),
        "low": _clean(low),
        "levels": {key: _clean(value) for key, value in levels.items()},
    }


def support_resistance(df: pd.DataFrame, window: int = 5, max_levels: int = 4) -> dict[str, Any]:
    if len(df) < window * 3:
        return {"support": [], "resistance": []}
    recent = df.tail(150).reset_index(drop=True)
    pivots_low = []
    pivots_high = []
    for index in range(window, len(recent) - window):
        low = float(recent.loc[index, "low"])
        high = float(recent.loc[index, "high"])
        if low == float(recent["low"].iloc[index - window : index + window + 1].min()):
            pivots_low.append(low)
        if high == float(recent["high"].iloc[index - window : index + window + 1].max()):
            pivots_high.append(high)
    price = float(recent["close"].iloc[-1])
    supports = sorted({round(level, 4) for level in pivots_low if level < price}, reverse=True)[:max_levels]
    resistances = sorted({round(level, 4) for level in pivots_high if level > price})[:max_levels]
    return {"support": supports, "resistance": resistances}


def relative_volume(df: pd.DataFrame, period: int = 20) -> float | None:
    if len(df) < period + 1:
        return None
    baseline = float(df["volume"].iloc[-period - 1 : -1].mean())
    if baseline <= 0:
        return None
    return _clean(float(df["volume"].iloc[-1]) / baseline, 2)


def classify_trend(df: pd.DataFrame) -> dict[str, Any]:
    if len(df) < 50:
        return {
            "direction": "sideways",
            "strength": 0,
            "label": "Insufficient data",
            "ema20": None,
            "ema50": None,
        }
    close = df["close"]
    ema20_value = float(ema(close, 20).iloc[-1])
    ema50_value = float(ema(close, 50).iloc[-1])
    adx_value = float(adx(df).iloc[-1]["adx"]) if len(df) >= 28 else 0
    price = float(close.iloc[-1])
    if price > ema20_value > ema50_value:
        direction = "bullish"
        label = "Bullish structure"
    elif price < ema20_value < ema50_value:
        direction = "bearish"
        label = "Bearish structure"
    else:
        direction = "sideways"
        label = "Sideways / transition"
    strength = min(100.0, max(0.0, adx_value * 2.5)) if direction != "sideways" else min(100.0, adx_value * 1.5)
    return {
        "direction": direction,
        "strength": _clean(strength, 1),
        "label": label,
        "ema20": _clean(ema20_value),
        "ema50": _clean(ema50_value),
        "adx": _clean(adx_value, 2),
    }


def analyze_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    if df.empty:
        return {
            "ok": False,
            "reason": "No candles",
            "summary": {},
            "series": {},
            "levels": {},
            "trend": {},
        }
    data = df.copy().reset_index(drop=True)
    data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
    close = data["close"].astype(float)
    timestamps = data["timestamp"]
    rsi14 = rsi(close, 14)
    macd_df = macd(close)
    boll_df = bollinger(close, 20, 2)
    atr14 = atr(data, 14)
    adx_df = adx(data, 14) if len(data) >= 28 else pd.DataFrame(
        {"adx": pd.Series(index=data.index, dtype=float), "plus_di": np.nan, "minus_di": np.nan}
    )
    stoch_df = stochastic(data)
    ema20 = ema(close, 20)
    ema50 = ema(close, 50)
    sma20 = sma(close, 20)
    vwap20 = vwap(data, 20)
    rvol = relative_volume(data)
    trend = classify_trend(data)
    price = float(close.iloc[-1])
    latest_rsi = _clean(rsi14.iloc[-1], 2)
    latest_macd = _clean(macd_df["macd"].iloc[-1], 4)
    latest_signal = _clean(macd_df["signal"].iloc[-1], 4)
    latest_hist = _clean(macd_df["histogram"].iloc[-1], 4)
    latest_atr = _clean(atr14.iloc[-1], 4)
    latest_adx = _clean(adx_df["adx"].iloc[-1], 2)
    latest_k = _clean(stoch_df["k"].iloc[-1], 2)
    latest_d = _clean(stoch_df["d"].iloc[-1], 2)
    latest_vwap = _clean(vwap20.iloc[-1], 4)
    latest_bb_upper = _clean(boll_df["upper"].iloc[-1], 4)
    latest_bb_lower = _clean(boll_df["lower"].iloc[-1], 4)
    latest_bb_middle = _clean(boll_df["middle"].iloc[-1], 4)

    signals: list[dict[str, Any]] = []
    if latest_rsi is not None:
        if latest_rsi < 30:
            signals.append({"indicator": "RSI", "signal": "bullish", "detail": "Oversold"})
        elif latest_rsi > 70:
            signals.append({"indicator": "RSI", "signal": "bearish", "detail": "Overbought"})
        else:
            signals.append({"indicator": "RSI", "signal": "neutral", "detail": "Mid-range"})
    if latest_hist is not None:
        signals.append(
            {
                "indicator": "MACD",
                "signal": "bullish" if latest_hist > 0 else "bearish",
                "detail": "Positive histogram" if latest_hist > 0 else "Negative histogram",
            }
        )
    if latest_adx is not None:
        signals.append(
            {
                "indicator": "ADX",
                "signal": "trend" if latest_adx >= 20 else "weak",
                "detail": f"ADX {latest_adx}",
            }
        )
    if latest_k is not None and latest_d is not None:
        signals.append(
            {
                "indicator": "Stochastic",
                "signal": "bullish" if latest_k > latest_d and latest_k < 80 else ("bearish" if latest_k < latest_d and latest_k > 20 else "neutral"),
                "detail": f"K {latest_k} / D {latest_d}",
            }
        )
    if rvol is not None:
        signals.append(
            {
                "indicator": "Relative volume",
                "signal": "active" if rvol >= 1.5 else "normal",
                "detail": f"{rvol}x 20-bar average",
            }
        )

    support_resistance_levels = support_resistance(data)
    return {
        "ok": True,
        "price": _clean(price),
        "summary": {
            "rsi": latest_rsi,
            "macd": latest_macd,
            "macd_signal": latest_signal,
            "macd_histogram": latest_hist,
            "ema20": _clean(ema20.iloc[-1]),
            "ema50": _clean(ema50.iloc[-1]),
            "sma20": _clean(sma20.iloc[-1]),
            "vwap": latest_vwap,
            "bollinger_upper": latest_bb_upper,
            "bollinger_middle": latest_bb_middle,
            "bollinger_lower": latest_bb_lower,
            "atr": latest_atr,
            "adx": latest_adx,
            "plus_di": _clean(adx_df["plus_di"].iloc[-1], 2),
            "minus_di": _clean(adx_df["minus_di"].iloc[-1], 2),
            "stochastic_k": latest_k,
            "stochastic_d": latest_d,
            "relative_volume": rvol,
        },
        "trend": trend,
        "levels": {
            "fibonacci": fibonacci_levels(data),
            **support_resistance_levels,
        },
        "signals": signals,
        "series": {
            "price": _series_points(timestamps, close),
            "ema20": _series_points(timestamps, ema20),
            "ema50": _series_points(timestamps, ema50),
            "sma20": _series_points(timestamps, sma20),
            "rsi": _series_points(timestamps, rsi14, 2),
            "macd": _series_points(timestamps, macd_df["macd"]),
            "macd_signal": _series_points(timestamps, macd_df["signal"]),
            "bollinger_upper": _series_points(timestamps, boll_df["upper"]),
            "bollinger_lower": _series_points(timestamps, boll_df["lower"]),
            "vwap": _series_points(timestamps, vwap20),
        },
        "candles": int(len(data)),
        "last_timestamp": timestamps.iloc[-1].isoformat(),
    }
