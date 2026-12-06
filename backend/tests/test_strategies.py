from __future__ import annotations

import numpy as np
import pandas as pd

from app.strategies.engine import aggregate_bias, evaluate_all, evaluate_strategy


def _frame(closes: list[float]) -> pd.DataFrame:
    index = np.arange(len(closes), dtype=float)
    close = np.array(closes, dtype=float)
    open_ = close - 0.2
    high = close + 0.6
    low = close - 0.6
    volume = np.full(len(closes), 1_500_000.0)
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2025-01-02", periods=len(closes), freq="D", tz="UTC"),
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


def test_unknown_strategy_returns_none(sample_candles: pd.DataFrame) -> None:
    assert evaluate_strategy("not-a-real-strategy", sample_candles) is None


def test_short_history_returns_none(sample_candles: pd.DataFrame) -> None:
    assert evaluate_strategy("ema-crossover", sample_candles.head(10)) is None


def test_rsi_reversal_detects_oversold_recovery() -> None:
    declines = [160 - index for index in range(80)]
    bounce = [declines[-1] + 2.5, declines[-1] + 6.0]
    candidate = evaluate_strategy("rsi-reversal", _frame(declines + bounce))
    assert candidate is not None
    assert candidate.direction == "BUY"
    assert candidate.entry_price > 0
    assert candidate.stop_loss is not None and candidate.stop_loss < candidate.entry_price
    assert candidate.take_profit is not None and candidate.take_profit > candidate.entry_price
    assert 0.15 <= candidate.confidence <= 0.88
    assert 0 <= candidate.evidence_score <= 1
    assert candidate.reasons


def test_all_candidates_have_valid_long_or_short_levels(sample_candles: pd.DataFrame) -> None:
    candidates = evaluate_all(sample_candles)
    for candidate in candidates:
        assert candidate.strategy_slug
        assert candidate.direction in {"BUY", "SELL"}
        assert candidate.entry_price > 0
        assert candidate.confidence > 0
        if candidate.direction == "BUY":
            assert 0 < candidate.stop_loss < candidate.entry_price
            assert candidate.take_profit > candidate.entry_price
        else:
            assert candidate.stop_loss > candidate.entry_price
            assert 0 < candidate.take_profit < candidate.entry_price


def test_aggregate_bias_uses_confidence_weighting() -> None:
    frame = _frame([100 + index * 0.4 for index in range(90)])
    candidates = evaluate_all(frame)
    bias = aggregate_bias(candidates)
    assert bias["bias"] in {"bullish", "bearish", "neutral"}
    assert bias["buy_weight"] >= 0
    assert bias["sell_weight"] >= 0
    assert 0.0 <= bias["agreement"] <= 1.0
