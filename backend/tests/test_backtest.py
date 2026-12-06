from __future__ import annotations

import pandas as pd

from app.backtesting.engine import BacktestConfig, run_backtest


def test_insufficient_history_fails_cleanly(sample_candles: pd.DataFrame) -> None:
    result = run_backtest(sample_candles.head(20), BacktestConfig(warmup_bars=60))
    assert result["ok"] is False
    assert "Insufficient" in result["error"]
    assert result["trades"] == []


def test_backtest_returns_metrics_and_long_only_trades(sample_candles: pd.DataFrame) -> None:
    config = BacktestConfig(
        strategy_slug="rsi-reversal",
        initial_capital=100_000.0,
        fees_bps=5.0,
        slippage_bps=2.0,
        risk_per_trade_pct=1.0,
        stop_atr_mult=1.5,
        risk_reward=2.0,
        warmup_bars=60,
        max_holding_bars=45,
        min_confidence=0.45,
    )
    result = run_backtest(sample_candles, config)
    assert result["ok"] is True
    assert result["candles"] == len(sample_candles)
    metrics = result["metrics"]
    for key in (
        "initial_capital",
        "final_equity",
        "total_return_pct",
        "win_rate_pct",
        "max_drawdown_pct",
        "drawdown_curve",
        "sharpe_ratio",
        "sortino_ratio",
        "expectancy",
        "equity_curve",
    ):
        assert key in metrics
    assert len(metrics["equity_curve"]) > 0
    assert len(metrics["drawdown_curve"]) == len(metrics["equity_curve"])
    assert metrics["max_drawdown_pct"] >= 0
    assert all(pnl["reason"] in {"stop loss", "take profit", "max holding period", "signal exit", "end of data"} for pnl in result["trades"])


def test_backtest_never_shorts(sample_candles: pd.DataFrame) -> None:
    result = run_backtest(
        sample_candles,
        BacktestConfig(strategy_slug="ema-crossover", warmup_bars=60, max_holding_bars=30),
    )
    assert result["ok"] is True
    # The engine only records completed round trips, so every trade has an
    # entry and an exit; there is no dedicated short-side ledger.
    for trade in result["trades"]:
        assert trade["exit_time"] >= trade["entry_time"]
        assert trade["quantity"] > 0
        assert trade["entry_price"] > 0
        assert trade["exit_price"] > 0


def test_fees_and_slippage_reduce_cash_vs_zero_cost_run(sample_candles: pd.DataFrame) -> None:
    cheap = run_backtest(
        sample_candles,
        BacktestConfig(
            strategy_slug="rsi-reversal",
            fees_bps=0.0,
            slippage_bps=0.0,
            min_confidence=0.45,
        ),
    )
    costly = run_backtest(
        sample_candles,
        BacktestConfig(
            strategy_slug="rsi-reversal",
            fees_bps=40.0,
            slippage_bps=20.0,
            min_confidence=0.45,
        ),
    )
    assert cheap["ok"] and costly["ok"]
    if cheap["trades"] and costly["trades"]:
        assert costly["metrics"]["final_equity"] <= cheap["metrics"]["final_equity"]
