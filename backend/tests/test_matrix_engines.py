"""Rules every indicator, pattern, strategy and backtest must obey on every market shape."""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from app.analytics.metrics import max_drawdown, sharpe_ratio, sortino_ratio, summarize_trades, trade_statistics
from app.backtesting.engine import BacktestConfig, run_backtest
from app.binary.backtest import run_backtest as run_binary_backtest
from app.binary.backtest import summarize, wilson_lower_bound
from app.binary.strategies import WARMUP_BARS, break_even_win_rate, evaluate, indicator_frame
from app.indicators import engine as ind
from app.patterns.engine import detect_all
from app.strategies.engine import STRATEGIES, evaluate_all, evaluate_strategy
from tests.helpers import MARKETS

markets = pytest.mark.parametrize("market", MARKETS)
TOL = 1e-9


# ── indicators ────────────────────────────────────────────────────────────────

INDICATORS = {
    "sma": lambda d: ind.sma(d["close"], 20),
    "ema": lambda d: ind.ema(d["close"], 20),
    "rsi": lambda d: ind.rsi(d["close"], 14),
    "macd": lambda d: ind.macd(d["close"])["histogram"],
    "bollinger": lambda d: ind.bollinger(d["close"])["upper"],
    "atr": lambda d: ind.atr(d, 14),
    "adx": lambda d: ind.adx(d, 14)["adx"],
    "stochastic": lambda d: ind.stochastic(d)["k"],
    "vwap": lambda d: ind.vwap(d, 20),
}


@markets
@pytest.mark.parametrize("name", INDICATORS)
def test_indicators_never_look_into_the_future(market, name) -> None:
    """The value on a bar is the same whether or not later bars exist yet."""
    data = MARKETS[market]
    full, past = INDICATORS[name](data), INDICATORS[name](data.iloc[:180])
    np.testing.assert_allclose(full.iloc[:180], past, rtol=1e-9, atol=1e-9, equal_nan=True)


@markets
@pytest.mark.parametrize("name", ["rsi", "adx", "stochastic"])
def test_oscillators_stay_between_0_and_100(market, name) -> None:
    values = INDICATORS[name](MARKETS[market]).dropna()
    assert ((values >= -TOL) & (values <= 100 + TOL)).all()


@markets
@pytest.mark.parametrize("name", ["sma", "vwap"])
def test_averages_stay_inside_the_price_range(market, name) -> None:
    data = MARKETS[market]
    values = INDICATORS[name](data).dropna()
    low, high = data["low"].min(), data["high"].max()
    assert ((values >= low * (1 - 1e-9)) & (values <= high * (1 + 1e-9))).all()


@markets
def test_atr_is_never_negative_and_bands_are_ordered(market) -> None:
    data = MARKETS[market]
    assert (ind.atr(data).dropna() >= 0).all()
    bands = ind.bollinger(data["close"]).dropna(subset=["upper", "middle", "lower"])
    assert (bands["upper"] >= bands["middle"] - TOL).all()
    assert (bands["middle"] >= bands["lower"] - TOL).all()


@markets
def test_support_is_below_and_resistance_above_the_price(market) -> None:
    data = MARKETS[market]
    price = float(data["close"].iloc[-1])
    levels = ind.support_resistance(data)
    # Levels are rounded to 4 decimals for display.
    assert all(level <= price + 1e-4 for level in levels["support"])
    assert all(level >= price - 1e-4 for level in levels["resistance"])


@markets
def test_fibonacci_levels_descend_from_high_to_low(market) -> None:
    values = list(ind.fibonacci_levels(MARKETS[market])["levels"].values())
    assert values == sorted(values, reverse=True)


@markets
@pytest.mark.parametrize("bars", [1, 2, 5, 14, 20, 27, 28, 49, 50, 260])
def test_analysis_is_valid_json_at_any_history_length(market, bars) -> None:
    """NaN or Infinity here would break the API response."""
    result = ind.analyze_dataframe(MARKETS[market].head(bars))
    assert result["ok"] is True
    json.dumps(result, allow_nan=False)


@markets
@pytest.mark.parametrize("bars", [1, 3, 25, 40, 120, 260])
def test_patterns_are_well_formed(market, bars) -> None:
    result = detect_all(MARKETS[market].head(bars))
    json.dumps(result, allow_nan=False)
    assert result["bias"] in {"bullish", "bearish", "neutral"}
    for item in result["combined"]:
        assert item["direction"] in {"bullish", "bearish", "neutral"}
        assert 0 < item["confidence"] < 1


# ── strategies ────────────────────────────────────────────────────────────────


@markets
@pytest.mark.parametrize("slug", STRATEGIES)
def test_every_signal_has_usable_levels(market, slug) -> None:
    data = MARKETS[market]
    for end in range(60, len(data) + 1, 10):
        signal = evaluate_strategy(slug, data.iloc[:end])
        if signal is None:
            continue
        assert 0 < signal.confidence < 1
        assert 0 < signal.conditions_met <= signal.conditions_total
        assert signal.strategy_slug == slug
        if signal.direction == "BUY":
            assert signal.stop_loss < signal.entry_price < signal.take_profit
        else:
            assert signal.direction == "SELL"
            assert signal.stop_loss > signal.entry_price > signal.take_profit


@pytest.mark.parametrize("slug", STRATEGIES)
def test_no_strategy_trades_a_market_that_does_not_move(slug) -> None:
    assert evaluate_strategy(slug, MARKETS["flat"]) is None


@pytest.mark.parametrize("slug", STRATEGIES)
def test_bad_parameters_never_crash_a_scan(slug) -> None:
    broken = dict.fromkeys(("fast", "slow", "period", "std", "lookback", "adx_min", "volume_mult", "rsi_min", "rr"), "x")
    evaluate_strategy(slug, MARKETS["uptrend"], broken)  # returns None or a signal, never raises


@pytest.mark.parametrize("market", ["uptrend", "downtrend"])
def test_trend_strategies_follow_the_trend(market) -> None:
    expected = "BUY" if market == "uptrend" else "SELL"
    data = MARKETS[market]
    signals = [evaluate_strategy("trend-following", data.iloc[:end]) for end in range(100, 261, 5)]
    directions = {signal.direction for signal in signals if signal}
    assert directions == {expected}


@markets
def test_evaluate_all_matches_the_single_strategies(market) -> None:
    together = {item.strategy_slug for item in evaluate_all(MARKETS[market])}
    alone = {slug for slug in STRATEGIES if evaluate_strategy(slug, MARKETS[market])}
    assert together == alone


# ── backtests ─────────────────────────────────────────────────────────────────


@markets
@pytest.mark.parametrize("slug", STRATEGIES)
def test_backtest_books_balance(market, slug) -> None:
    config = BacktestConfig(strategy_slug=slug, max_holding_bars=20)
    result = run_backtest(MARKETS[market], config)
    assert result["ok"]
    metrics, trades = result["metrics"], result["trades"]
    total = sum(trade["pnl"] for trade in trades)
    # Each trade is rounded to a cent.
    assert metrics["final_equity"] == pytest.approx(config.initial_capital + total, abs=0.01 * (len(trades) + 2))
    assert metrics["winning_trades"] + metrics["losing_trades"] <= metrics["total_trades"] == len(trades)
    assert 0 <= metrics["max_drawdown_pct"] <= 100
    for earlier, later in zip(trades, trades[1:]):
        assert later["entry_time"] >= earlier["exit_time"]  # one position at a time
    for trade in trades:
        assert trade["quantity"] > 0 and trade["bars_held"] <= config.max_holding_bars
        assert trade["quantity"] * trade["entry_price"] <= max(metrics["equity_curve"]) * 1.001  # no leverage
    json.dumps({**metrics}, allow_nan=False)


@markets
def test_higher_costs_never_improve_a_backtest(market) -> None:
    def final(cost: float) -> float:
        config = BacktestConfig(strategy_slug="pullback-strategy", fees_bps=cost, slippage_bps=0, risk_per_trade_pct=0.2)
        return run_backtest(MARKETS[market], config)["metrics"]["final_equity"]

    assert final(50) <= final(0) + 0.01


@pytest.mark.parametrize("cut", [120, 160, 200])
@pytest.mark.parametrize("slug", ["pullback-strategy", "macd-momentum", "breakout-confirmation"])
def test_backtest_past_does_not_depend_on_the_future(slug, cut) -> None:
    config = BacktestConfig(strategy_slug=slug)
    full = run_backtest(MARKETS["random_walk"], config)["trades"]
    partial = run_backtest(MARKETS["random_walk"].head(cut), config)["trades"]
    closed = [trade for trade in partial if trade["reason"] != "end of data"]
    assert full[: len(closed)] == closed


# ── metrics ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("curve", "expected"),
    [([100, 110, 120], 0), ([100, 50], 50), ([100, 200, 100, 300], 50), ([], 0), ([100], 0), ([100, 90, 95, 81], 19)],
)
def test_max_drawdown(curve, expected) -> None:
    assert max_drawdown(curve)[0] == pytest.approx(expected)


@pytest.mark.parametrize("returns", [[], [0.1], [0.0, 0.0, 0.0]])
def test_ratios_are_undefined_without_variation(returns) -> None:
    assert sharpe_ratio(returns) is None and sortino_ratio(returns) is None


@pytest.mark.parametrize("pnls", [[], [5], [-5], [0], [5, -5], [10, 20, -3], [-1, -2, -3], [0, 0, 7]])
def test_trade_statistics_are_consistent(pnls) -> None:
    trades = [{"pnl": pnl} for pnl in pnls]
    stats = trade_statistics(trades)
    summary = summarize_trades(trades, [100.0, 100.0 + sum(pnls)], 100.0)
    json.dumps([stats, summary], allow_nan=False)
    assert stats["count"] == summary["total_trades"] == len(pnls)
    assert stats["win_rate_pct"] == summary["win_rate_pct"]
    assert (stats["profit_factor"] is None) == (not any(pnl < 0 for pnl in pnls))


def test_a_huge_gain_over_two_bars_does_not_overflow() -> None:
    assert summarize_trades([], [1.0, 1e9], 1.0, 98_280)["annualized_return_pct"] is None


# ── CALL/PUT rules ────────────────────────────────────────────────────────────


@markets
@pytest.mark.parametrize("bar", [60, 100, 150, 200, 259])
def test_binary_rule_is_the_same_live_and_in_a_backtest(market, bar) -> None:
    """Live sees data up to now; the backtester sees the whole file. They must agree."""
    data = MARKETS[market]
    replay = evaluate(indicator_frame(data), bar)
    live = evaluate(indicator_frame(data.iloc[: bar + 1]))
    assert (live.direction, live.strategy, live.confidence, live.regime) == (
        replay.direction, replay.strategy, replay.confidence, replay.regime,
    )
    assert live.direction in {"CALL", "PUT", "NO_TRADE"}
    assert (live.confidence == 0) == (live.direction == "NO_TRADE")


@markets
@pytest.mark.parametrize("expiry", [1, 3, 5])
def test_binary_backtest_totals_add_up(market, expiry) -> None:
    result = run_binary_backtest(MARKETS[market], expiry_bars=expiry)
    overall = result["overall"]
    assert overall["signals"] == overall["wins"] + overall["losses"] + overall["ties"]
    assert overall["signals"] == sum(result[part]["signals"] for part in ("in_sample", "out_of_sample"))
    assert overall["signals"] == sum(fold["signals"] for fold in result["walk_forward"])
    assert overall["signals"] == sum(group["signals"] for group in result["by_strategy"].values())
    assert overall["net_units"] == pytest.approx(overall["wins"] * 0.85 - overall["losses"], abs=0.01)
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("bars", range(0, WARMUP_BARS + 1, 12))
def test_binary_rules_wait_for_enough_history(bars) -> None:
    if bars:
        assert evaluate(indicator_frame(MARKETS["uptrend"].head(bars))).direction == "NO_TRADE"


@pytest.mark.parametrize("payout", range(50, 101, 10))
def test_break_even_really_breaks_even(payout) -> None:
    rate = break_even_win_rate(payout)
    assert rate * payout / 100 - (1 - rate) == pytest.approx(0)


@pytest.mark.parametrize("total", [1, 10, 30, 100, 1000])
@pytest.mark.parametrize("share", [0.0, 0.5, 0.6, 1.0])
def test_confidence_bound_is_cautious(total, share) -> None:
    wins = int(total * share)
    bound = wilson_lower_bound(wins, total)
    assert -TOL <= bound <= wins / total + TOL
    assert bound <= wilson_lower_bound(wins * 10, total * 10) + TOL  # more data, less doubt


@pytest.mark.parametrize(
    ("results", "streak"), [("WLLW", 2), ("LLL", 3), ("WWW", 0), ("LTL", 2), ("", 0), ("LWLWLL", 2)]
)
def test_worst_losing_streak(results, streak) -> None:
    names = {"W": "WIN", "L": "LOSS", "T": "TIE"}
    assert summarize([{"result": names[r]} for r in results], 85)["worst_losing_streak"] == streak


def test_all_market_fixtures_are_valid_candles() -> None:
    for name, data in MARKETS.items():
        assert len(data) == 260, name
        assert (data["high"] >= data[["open", "close"]].max(axis=1)).all(), name
        assert (data["low"] <= data[["open", "close"]].min(axis=1)).all(), name
        assert (data["low"] > 0).all(), name
        assert not any(math.isnan(x) for x in data["close"]), name
        assert pd.api.types.is_datetime64_any_dtype(data["timestamp"]), name
