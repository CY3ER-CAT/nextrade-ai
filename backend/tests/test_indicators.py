from __future__ import annotations

import math

import pandas as pd
import pytest

from app.indicators.engine import (
    adx,
    analyze_dataframe,
    atr,
    bollinger,
    ema,
    macd,
    rsi,
    sma,
    support_resistance,
)


def test_sma_matches_manual_mean() -> None:
    close = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    result = sma(close, 3)
    assert math.isnan(result.iloc[1])
    assert result.iloc[2] == pytest.approx(2.0)
    assert result.iloc[4] == pytest.approx(4.0)


def test_ema_reacts_to_direction() -> None:
    rising = pd.Series([float(value) for value in range(1, 80)])
    falling = rising.iloc[::-1].reset_index(drop=True)
    assert ema(rising, 20).iloc[-1] > ema(rising, 20).iloc[-2]
    assert ema(falling, 20).iloc[-1] < ema(falling, 20).iloc[-2]


def test_rsi_bounds_and_extremes() -> None:
    rising = pd.Series([float(value) for value in range(1, 120)])
    falling = rising.iloc[::-1].reset_index(drop=True)
    assert rsi(rising, 14).iloc[-1] == pytest.approx(100.0)
    assert rsi(falling, 14).iloc[-1] == pytest.approx(0.0)
    mixed = pd.Series([100 + math.sin(index / 3.0) * 5 for index in range(120)])
    values = rsi(mixed, 14).dropna()
    assert not values.empty
    assert values.between(0, 100).all()


def test_macd_histogram_is_line_minus_signal() -> None:
    close = pd.Series([100 + math.sin(index / 5.0) * 4 for index in range(120)])
    frame = macd(close)
    valid = frame.dropna()
    assert not valid.empty
    assert ((valid["histogram"] - (valid["macd"] - valid["signal"])).abs() < 1e-9).all()


def test_bollinger_bands_are_ordered(sample_candles: pd.DataFrame) -> None:
    bands = bollinger(sample_candles["close"].astype(float)).dropna()
    assert not bands.empty
    assert (bands["upper"] >= bands["middle"]).all()
    assert (bands["middle"] >= bands["lower"]).all()


def test_atr_and_adx_are_positive(sample_candles: pd.DataFrame) -> None:
    atr_values = atr(sample_candles, 14).dropna()
    adx_frame = adx(sample_candles, 14).dropna(subset=["adx"])
    assert not atr_values.empty and (atr_values >= 0).all()
    assert not adx_frame.empty and (adx_frame["adx"] >= 0).all()


def test_support_resistance_levels_are_sane(sample_candles: pd.DataFrame) -> None:
    levels = support_resistance(sample_candles, window=5, max_levels=4)
    price = float(sample_candles["close"].iloc[-1])
    for support in levels["support"]:
        assert support > 0
    for resistance in levels["resistance"]:
        assert resistance > 0
    assert price > 0


def test_analyze_dataframe_returns_full_contract(sample_candles: pd.DataFrame) -> None:
    result = analyze_dataframe(sample_candles)
    assert result["ok"] is True
    assert result["price"] == pytest.approx(float(sample_candles["close"].iloc[-1]), rel=1e-5)
    assert "rsi" in result["summary"]
    assert "ema20" in result["summary"]
    assert len(result["series"]["price"]) > 100
    assert isinstance(result["signals"], list) and result["signals"]
    assert result["trend"]["direction"] in {"bullish", "bearish", "sideways"}
    assert result["levels"]["fibonacci"]


def test_analyze_dataframe_handles_empty_input() -> None:
    empty = pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    result = analyze_dataframe(empty)
    assert result["ok"] is False
    assert result["summary"] == {}
