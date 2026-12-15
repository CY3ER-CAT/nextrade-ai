"""Scorecard: per-strategy/asset breakdown and the real-money readiness gate."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.analytics.scorecard import MIN_TRADES, readiness, scorecard

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _trades(pnls, *, days=20, strategy="ema", symbol="AAPL"):
    step = timedelta(days=days / max(len(pnls), 1))
    return [
        {"pnl": pnl, "strategy": strategy, "symbol": symbol, "opened_at": START + step * i, "closed_at": START + step * (i + 1)}
        for i, pnl in enumerate(pnls)
    ]


def _check(result, name):
    return next(check for check in result["checks"] if check["name"] == name)


def test_no_trades_is_not_ready() -> None:
    result = readiness([], 0.0)
    assert result["ready"] is False
    assert _check(result, "Profit factor")["passed"] is False


def test_profitable_long_test_is_ready() -> None:
    trades = _trades([30.0, -10.0] * (MIN_TRADES // 2 + 1), days=20)
    result = readiness(trades, 4.0)
    assert result["ready"] is True, result["checks"]


def test_each_check_can_fail_on_its_own() -> None:
    good = _trades([30.0, -10.0] * 16, days=20)
    assert _check(readiness(good[:10], 4.0), "Enough closed trades")["passed"] is False
    assert _check(readiness(_trades([30.0, -10.0] * 16, days=5), 4.0), "Long enough test")["passed"] is False
    assert _check(readiness(_trades([10.0, -11.0] * 16), 4.0), "Profitable after fees")["passed"] is False
    assert _check(readiness(_trades([11.0, -10.0] * 16), 4.0), "Profit factor")["passed"] is False  # 1.1
    assert _check(readiness(good, 12.5), "Worst drop (max drawdown)")["passed"] is False
    for trades, dd in [(good[:10], 4.0), (good, 12.5)]:
        assert readiness(trades, dd)["ready"] is False


def test_breakdown_groups_and_sorts_by_net_pnl() -> None:
    trades = _trades([10.0, -5.0], strategy="ema", symbol="AAPL") + _trades([-20.0], strategy="rsi", symbol="TSLA")
    card = scorecard(trades, 1.0)
    assert [row["name"] for row in card["by_strategy"]] == ["ema", "rsi"]
    ema = card["by_strategy"][0]
    assert ema == {"name": "ema", "trades": 2, "win_rate_pct": 50.0, "net_pnl": 5.0, "profit_factor": 2.0, "average_pnl": 2.5}
    assert card["by_symbol"][1]["profit_factor"] == 0.0  # only losses
