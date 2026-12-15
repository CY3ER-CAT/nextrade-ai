"""CALL/PUT strategy rules, shared by the live engine and the backtester.

Everything here is causal: indicators use rolling/EWM windows, so the value
on bar *i* depends only on bars <= *i*. ``indicator_frame`` is computed once
over completed candles and ``evaluate`` reads a single row (and the row
before it for crosses). The backtester calls the same two functions on every
bar, which is what makes a backtest a fair preview of live behaviour.

No parameter here was fitted to data. They are textbook defaults, which keeps
out-of-sample results meaningful.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from app.indicators.engine import adx, atr, bollinger, ema, macd, rsi, stochastic

WARMUP_BARS = 60
STRATEGIES = ("trend_pullback", "rsi_reversal", "bollinger_reversion", "momentum_breakout")


@dataclass(slots=True)
class Vote:
    strategy: str
    direction: str  # CALL | PUT
    strength: float  # 0..1
    reason: str


@dataclass(slots=True)
class Evaluation:
    direction: str  # CALL | PUT | NO_TRADE
    strategy: str
    confidence: float
    regime: str
    reason: str
    votes: list[Vote] = field(default_factory=list)
    features: dict[str, Any] = field(default_factory=dict)


def indicator_frame(candles: pd.DataFrame) -> pd.DataFrame:
    """Add every indicator the rules use. ``candles`` must be completed bars only."""
    df = candles.reset_index(drop=True).copy()
    close = df["close"]
    df["ema9"] = ema(close, 9)
    df["ema21"] = ema(close, 21)
    df["ema50"] = ema(close, 50)
    df["rsi"] = rsi(close, 14)
    stoch = stochastic(df, 14, 3)
    df["stoch_k"], df["stoch_d"] = stoch.iloc[:, 0], stoch.iloc[:, 1]
    bands = bollinger(close, 20, 2.0)
    df["bb_upper"], df["bb_lower"], df["bb_mid"] = bands["upper"], bands["lower"], bands["middle"]
    trend = adx(df, 14)
    df["adx"], df["plus_di"], df["minus_di"] = trend["adx"], trend["plus_di"], trend["minus_di"]
    df["atr"] = atr(df, 14)
    df["atr_pct"] = df["atr"] / close
    # Median volatility over the previous 100 bars (shifted: excludes this bar).
    df["atr_pct_median"] = df["atr_pct"].shift(1).rolling(100, min_periods=30).median()
    df["macd_hist"] = macd(close)["histogram"]
    df["high20"] = df["high"].shift(1).rolling(20, min_periods=20).max()
    df["low20"] = df["low"].shift(1).rolling(20, min_periods=20).min()
    return df


def regime_of(row: pd.Series) -> str:
    ratio = row["atr_pct"] / row["atr_pct_median"] if row["atr_pct_median"] else np.nan
    if pd.notna(ratio) and ratio > 2.5:
        return "volatile"
    if pd.notna(ratio) and ratio < 0.3:
        return "dead"
    if row["adx"] >= 25:
        return "trending"
    if row["adx"] < 20:
        return "ranging"
    return "mixed"


def _votes(row: pd.Series, prev: pd.Series, regime: str) -> list[Vote]:
    votes: list[Vote] = []

    # 1. Trend pullback: aligned EMAs, RSI back to neutral, price holding the trend.
    if regime in {"trending", "mixed"}:
        if row["ema9"] > row["ema21"] > row["ema50"] and 40 <= row["rsi"] <= 55 and row["close"] > row["ema21"]:
            votes.append(Vote("trend_pullback", "CALL", 0.6, "uptrend (EMA 9>21>50) pulled back, RSI neutral"))
        elif row["ema9"] < row["ema21"] < row["ema50"] and 45 <= row["rsi"] <= 60 and row["close"] < row["ema21"]:
            votes.append(Vote("trend_pullback", "PUT", 0.6, "downtrend (EMA 9<21<50) pulled back, RSI neutral"))

    # 2. RSI reversal, only when the market is ranging.
    if regime == "ranging":
        crossed_up = prev["stoch_k"] <= prev["stoch_d"] and row["stoch_k"] > row["stoch_d"]
        crossed_down = prev["stoch_k"] >= prev["stoch_d"] and row["stoch_k"] < row["stoch_d"]
        if row["rsi"] < 30 and crossed_up and row["stoch_k"] < 25:
            votes.append(Vote("rsi_reversal", "CALL", 0.65, f"oversold (RSI {row['rsi']:.0f}) with stochastic turning up"))
        elif row["rsi"] > 70 and crossed_down and row["stoch_k"] > 75:
            votes.append(Vote("rsi_reversal", "PUT", 0.65, f"overbought (RSI {row['rsi']:.0f}) with stochastic turning down"))

    # 3. Bollinger reversion: closed outside a band, then back inside.
    if regime in {"ranging", "mixed"}:
        if prev["close"] < prev["bb_lower"] and row["close"] > row["bb_lower"]:
            votes.append(Vote("bollinger_reversion", "CALL", 0.55, "closed back inside the lower Bollinger band"))
        elif prev["close"] > prev["bb_upper"] and row["close"] < row["bb_upper"]:
            votes.append(Vote("bollinger_reversion", "PUT", 0.55, "closed back inside the upper Bollinger band"))

    # 4. Momentum breakout: new 20-bar extreme in a strengthening trend.
    if regime == "trending" and row["adx"] > prev["adx"]:
        if row["close"] > row["high20"] and row["macd_hist"] > 0 and row["plus_di"] > row["minus_di"]:
            votes.append(Vote("momentum_breakout", "CALL", 0.6, "broke the 20-bar high with rising ADX"))
        elif row["close"] < row["low20"] and row["macd_hist"] < 0 and row["minus_di"] > row["plus_di"]:
            votes.append(Vote("momentum_breakout", "PUT", 0.6, "broke the 20-bar low with rising ADX"))
    return votes


def evaluate(frame: pd.DataFrame, index: int | None = None) -> Evaluation:
    """Decide CALL / PUT / NO_TRADE on bar ``index`` (default: the last bar)."""
    i = len(frame) - 1 if index is None else index
    if i < WARMUP_BARS or i < 1:
        return Evaluation("NO_TRADE", "", 0.0, "", "not enough history")
    row, prev = frame.iloc[i], frame.iloc[i - 1]
    needed = ["ema50", "rsi", "stoch_k", "bb_lower", "adx", "atr_pct", "macd_hist", "high20"]
    if row[needed].isna().any() or prev[needed].isna().any():
        return Evaluation("NO_TRADE", "", 0.0, "", "indicators not ready")

    regime = regime_of(row)
    features = {
        "rsi": round(float(row["rsi"]), 2),
        "adx": round(float(row["adx"]), 2),
        "atr_pct": round(float(row["atr_pct"]) * 100, 4),
        "ema9_vs_21": round(float(row["ema9"] / row["ema21"] - 1) * 100, 4),
        "stoch_k": round(float(row["stoch_k"]), 2),
        "close": float(row["close"]),
        "bar_time": str(row["timestamp"]) if "timestamp" in row else None,
    }
    if regime in {"volatile", "dead"}:
        reason = "volatility abnormally high (anomaly protection)" if regime == "volatile" else "market too quiet"
        return Evaluation("NO_TRADE", "", 0.0, regime, reason, features=features)

    votes = _votes(row, prev, regime)
    if not votes:
        return Evaluation("NO_TRADE", "", 0.0, regime, "no strategy has a setup", features=features)
    directions = {vote.direction for vote in votes}
    if len(directions) > 1:
        return Evaluation(
            "NO_TRADE", "", 0.0, regime, "strategies disagree on direction", votes=votes, features=features
        )
    best = max(votes, key=lambda vote: vote.strength)
    # Agreement between independent rules adds confidence, capped well below certainty.
    confidence = min(0.85, best.strength + 0.08 * (len(votes) - 1))
    reason = "; ".join(vote.reason for vote in votes)
    return Evaluation(best.direction, best.strategy, round(confidence, 3), regime, reason, votes=votes, features=features)


def completed_bars(candles: pd.DataFrame, timeframe_minutes: int, now: pd.Timestamp) -> pd.DataFrame:
    """Drop the still-forming last bar (its period has not ended yet)."""
    if candles.empty:
        return candles
    end_of_last = candles["timestamp"].iloc[-1] + pd.Timedelta(minutes=timeframe_minutes)
    return candles.iloc[:-1] if end_of_last > now else candles


def break_even_win_rate(payout_pct: float) -> float:
    """Win rate needed to break even when a win pays ``payout_pct`` and a loss costs the stake."""
    return 1.0 / (1.0 + payout_pct / 100.0)
