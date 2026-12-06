from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd


def _safe(value: Any, digits: int = 4) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _trend_direction(df: pd.DataFrame) -> str:
    if len(df) < 5:
        return "neutral"
    change = float(df["close"].iloc[-1]) - float(df["close"].iloc[-5])
    if change > 0:
        return "bullish"
    if change < 0:
        return "bearish"
    return "neutral"


def detect_candlesticks(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Deterministic candlestick pattern detection on the most recent candles."""
    if len(df) < 3:
        return []
    data = df.reset_index(drop=True)
    results: list[dict[str, Any]] = []
    last = data.iloc[-1]
    prev = data.iloc[-2]
    body = abs(float(last["close"]) - float(last["open"]))
    total_range = max(float(last["high"]) - float(last["low"]), 1e-9)
    upper = float(last["high"]) - max(float(last["open"]), float(last["close"]))
    lower = min(float(last["open"]), float(last["close"])) - float(last["low"])
    avg_body = float(
        (data["close"].tail(20) - data["open"].tail(20)).abs().replace(0, np.nan).median()
    )
    if not math.isfinite(avg_body) or avg_body <= 0:
        avg_body = total_range * 0.4
    trend = _trend_direction(data.tail(10))

    if body <= total_range * 0.1:
        results.append(
            {
                "name": "Doji",
                "type": "candlestick",
                "direction": "neutral",
                "confidence": 0.45,
                "description": "Open and close are nearly equal; indecision.",
            }
        )

    if lower > body * 2 and upper < body * 0.8 and trend == "bearish":
        results.append(
            {
                "name": "Hammer",
                "type": "candlestick",
                "direction": "bullish",
                "confidence": 0.62,
                "description": "Long lower wick after a decline; potential reversal.",
            }
        )

    if upper > body * 2 and lower < body * 0.8 and trend == "bullish":
        results.append(
            {
                "name": "Shooting Star",
                "type": "candlestick",
                "direction": "bearish",
                "confidence": 0.62,
                "description": "Long upper wick after an advance; rejection at highs.",
            }
        )

    prev_open, prev_close = float(prev["open"]), float(prev["close"])
    last_open, last_close = float(last["open"]), float(last["close"])
    if (
        prev_close < prev_open
        and last_close > last_open
        and last_open <= prev_close
        and last_close >= prev_open
        and body > abs(prev_close - prev_open)
    ):
        results.append(
            {
                "name": "Bullish Engulfing",
                "type": "candlestick",
                "direction": "bullish",
                "confidence": 0.68,
                "description": "Bullish body engulfs previous bearish body.",
            }
        )
    if (
        prev_close > prev_open
        and last_close < last_open
        and last_open >= prev_close
        and last_close <= prev_open
        and body > abs(prev_close - prev_open)
    ):
        results.append(
            {
                "name": "Bearish Engulfing",
                "type": "candlestick",
                "direction": "bearish",
                "confidence": 0.68,
                "description": "Bearish body engulfs previous bullish body.",
            }
        )

    if len(data) >= 3:
        three = data.tail(3).reset_index(drop=True)
        bodies = [float(row["close"]) - float(row["open"]) for _, row in three.iterrows()]
        ranges = [max(float(row["high"]) - float(row["low"]), 1e-9) for _, row in three.iterrows()]
        mid_body = three["close"].iloc[1] - three["open"].iloc[1]
        small_middle = abs(mid_body) < min(
            abs(three["close"].iloc[0] - three["open"].iloc[0]),
            abs(three["close"].iloc[2] - three["open"].iloc[2]),
        ) * 0.6
        if bodies[0] < 0 and small_middle and bodies[2] > 0:
            results.append(
                {
                    "name": "Morning Star",
                    "type": "candlestick",
                    "direction": "bullish",
                    "confidence": 0.7,
                    "description": "Three-bar bottoming reversal formation.",
                }
            )
        if bodies[0] > 0 and small_middle and bodies[2] < 0:
            results.append(
                {
                    "name": "Evening Star",
                    "type": "candlestick",
                    "direction": "bearish",
                    "confidence": 0.7,
                    "description": "Three-bar topping reversal formation.",
                }
            )
        if all(b > 0 and abs(b) > r * 0.4 for b, r in zip(bodies, ranges)):
            results.append(
                {
                    "name": "Three White Soldiers",
                    "type": "candlestick",
                    "direction": "bullish",
                    "confidence": 0.66,
                    "description": "Three consecutive strong bullish candles.",
                }
            )
        if all(b < 0 and abs(b) > r * 0.4 for b, r in zip(bodies, ranges)):
            results.append(
                {
                    "name": "Three Black Crows",
                    "type": "candlestick",
                    "direction": "bearish",
                    "confidence": 0.66,
                    "description": "Three consecutive strong bearish candles.",
                }
            )
    return results


def _pivots(df: pd.DataFrame, window: int = 3) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    lows: list[tuple[int, float]] = []
    highs: list[tuple[int, float]] = []
    values_low = df["low"].to_numpy()
    values_high = df["high"].to_numpy()
    for index in range(window, len(df) - window):
        low_window = values_low[index - window : index + window + 1]
        high_window = values_high[index - window : index + window + 1]
        if values_low[index] <= low_window.min() + 1e-9:
            lows.append((index, float(values_low[index])))
        if values_high[index] >= high_window.max() - 1e-9:
            highs.append((index, float(values_high[index])))
    return lows, highs


def _fit_slope(points: list[tuple[int, float]]) -> float:
    if len(points) < 2:
        return 0.0
    x = np.array([p[0] for p in points], dtype=float)
    y = np.array([p[1] for p in points], dtype=float)
    x -= x.mean()
    denom = float((x**2).sum())
    if denom == 0:
        return 0.0
    return float((x * (y - y.mean())).sum() / denom)


def detect_chart_patterns(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Heuristic chart-pattern detection over recent swing pivots."""
    if len(df) < 40:
        return []
    data = df.tail(180).reset_index(drop=True)
    lows, highs = _pivots(data, window=3)
    price = float(data["close"].iloc[-1])
    results: list[dict[str, Any]] = []
    recent_highs = highs[-6:]
    recent_lows = lows[-6:]

    # Double top / bottom
    if len(recent_highs) >= 2:
        (i1, h1), (i2, h2) = recent_highs[-2], recent_highs[-1]
        if h2 > 0 and abs(h1 - h2) / h2 < 0.02 and i2 - i1 >= 5 and price < min(h1, h2) * 0.995:
            results.append(
                {
                    "name": "Double Top",
                    "type": "chart",
                    "direction": "bearish",
                    "confidence": 0.66,
                    "description": "Two similar highs followed by a breakdown.",
                    "levels": {"neckline": _safe(min(h1, h2))},
                }
            )
    if len(recent_lows) >= 2:
        (i1, l1), (i2, l2) = recent_lows[-2], recent_lows[-1]
        if l2 > 0 and abs(l1 - l2) / l2 < 0.02 and i2 - i1 >= 5 and price > max(l1, l2) * 1.005:
            results.append(
                {
                    "name": "Double Bottom",
                    "type": "chart",
                    "direction": "bullish",
                    "confidence": 0.66,
                    "description": "Two similar lows followed by a breakout.",
                    "levels": {"neckline": _safe(max(l1, l2))},
                }
            )

    # Head and shoulders
    if len(recent_highs) >= 3:
        (_, ls), (_, head), (_, rs) = recent_highs[-3:]
        if head > ls and head > rs and abs(ls - rs) / max(ls, rs) < 0.05 and price < min(ls, rs):
            neckline = min(recent_lows[-2:]) if len(recent_lows) >= 2 else min(ls, rs)
            results.append(
                {
                    "name": "Head and Shoulders",
                    "type": "chart",
                    "direction": "bearish",
                    "confidence": 0.64,
                    "description": "Higher head between two shoulders; neckline broken.",
                    "levels": {"neckline": _safe(neckline[1] if isinstance(neckline, tuple) else neckline)},
                }
            )
    if len(recent_lows) >= 3:
        (_, ls), (_, head), (_, rs) = recent_lows[-3:]
        if head < ls and head < rs and abs(ls - rs) / max(ls, rs) < 0.05 and price > max(ls, rs):
            results.append(
                {
                    "name": "Inverse Head and Shoulders",
                    "type": "chart",
                    "direction": "bullish",
                    "confidence": 0.64,
                    "description": "Lower head between two shoulders; neckline reclaimed.",
                }
            )

    # Triangles / wedges / channels from pivot slopes
    high_slope = _fit_slope(recent_highs[-4:])
    low_slope = _fit_slope(recent_lows[-4:])
    tolerance = price * 0.0015
    if abs(high_slope) < tolerance and abs(low_slope) < tolerance and len(recent_highs) >= 3 and len(recent_lows) >= 3:
        results.append(
            {
                "name": "Rectangle Channel",
                "type": "chart",
                "direction": "neutral",
                "confidence": 0.5,
                "description": "Price contained between horizontal support and resistance.",
            }
        )
    elif high_slope < -tolerance and low_slope > tolerance:
        results.append(
            {
                "name": "Symmetrical Triangle",
                "type": "chart",
                "direction": "neutral",
                "confidence": 0.55,
                "description": "Converging highs and lows; breakout pending.",
            }
        )
    elif high_slope < -tolerance and low_slope < -tolerance and high_slope < low_slope:
        results.append(
            {
                "name": "Falling Wedge",
                "type": "chart",
                "direction": "bullish",
                "confidence": 0.55,
                "description": "Contracting downward channel; upward break possible.",
            }
        )
    elif high_slope > tolerance and low_slope > tolerance and high_slope > low_slope:
        results.append(
            {
                "name": "Rising Wedge",
                "type": "chart",
                "direction": "bearish",
                "confidence": 0.55,
                "description": "Contracting upward channel; downward break possible.",
            }
        )

    # Flag / pennant: impulse followed by a tight consolidation
    if len(data) >= 25:
        impulse = data["close"].iloc[-25] - data["close"].iloc[-12]
        consolidation = data["close"].iloc[-12:].max() - data["close"].iloc[-12:].min()
        recent_range = data["close"].iloc[-12:].max() - data["close"].iloc[-12:].min()
        if abs(impulse) > 0 and consolidation / max(abs(impulse), 1e-9) < 0.6:
            direction = "bullish" if impulse > 0 else "bearish"
            name = "Bull Flag" if impulse > 0 else "Bear Flag"
            if recent_range / price < 0.035:
                results.append(
                    {
                        "name": name,
                        "type": "chart",
                        "direction": direction,
                        "confidence": 0.58,
                        "description": "Impulse move followed by a tight consolidation.",
                    }
                )
                if len(data) >= 20 and data["close"].iloc[-12:].std() / price < 0.015:
                    results.append(
                        {
                            "name": "Pennant",
                            "type": "chart",
                            "direction": direction,
                            "confidence": 0.5,
                            "description": "Very tight consolidation after a strong move.",
                        }
                    )
    return results


def detect_all(df: pd.DataFrame) -> dict[str, Any]:
    candles = detect_candlesticks(df)
    charts = detect_chart_patterns(df)
    combined = candles + charts
    bullish = sum(1 for item in combined if item["direction"] == "bullish")
    bearish = sum(1 for item in combined if item["direction"] == "bearish")
    if bullish > bearish:
        bias = "bullish"
    elif bearish > bullish:
        bias = "bearish"
    else:
        bias = "neutral"
    return {
        "candlestick": candles,
        "chart": charts,
        "combined": combined,
        "bias": bias,
        "bullish_count": bullish,
        "bearish_count": bearish,
        "detected": len(combined) > 0,
    }
