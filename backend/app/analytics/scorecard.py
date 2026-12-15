"""Paper-trading scorecard: per-strategy/per-asset results and a readiness gate.

The readiness gate is the roadmap's B6 rule: nothing is considered for real
money until paper results clear every check below. It is deliberately strict
and never adjusts itself.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

MIN_TRADES = 30
MIN_DAYS = 14
MIN_PROFIT_FACTOR = 1.2
MAX_DRAWDOWN_PCT = 10.0


def _group(trades: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    buckets: dict[str, list[float]] = defaultdict(list)
    for trade in trades:
        buckets[str(trade.get(key) or "unknown")].append(float(trade["pnl"]))
    rows = []
    for name, pnls in buckets.items():
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        gross_loss = -sum(losses)
        rows.append(
            {
                "name": name,
                "trades": len(pnls),
                "win_rate_pct": round(len(wins) / len(pnls) * 100, 1),
                "net_pnl": round(sum(pnls), 2),
                "profit_factor": round(sum(wins) / gross_loss, 2) if gross_loss > 0 else None,
                "average_pnl": round(sum(pnls) / len(pnls), 2),
            }
        )
    return sorted(rows, key=lambda row: row["net_pnl"], reverse=True)


def _days(trades: list[dict[str, Any]]) -> float:
    times = [t for trade in trades for t in (trade.get("opened_at"), trade.get("closed_at")) if isinstance(t, datetime)]
    if len(times) < 2:
        return 0.0
    return (max(times) - min(times)).total_seconds() / 86400


def readiness(trades: list[dict[str, Any]], max_drawdown_pct: float | None) -> dict[str, Any]:
    pnls = [float(trade["pnl"]) for trade in trades]
    net = sum(pnls)
    gross_profit = sum(p for p in pnls if p > 0)
    gross_loss = -sum(p for p in pnls if p < 0)
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else (None if not pnls else float("inf"))
    days = _days(trades)
    drawdown = abs(max_drawdown_pct or 0.0)
    checks = [
        {
            "name": "Enough closed trades",
            "value": len(pnls),
            "need": f"at least {MIN_TRADES}",
            "passed": len(pnls) >= MIN_TRADES,
        },
        {
            "name": "Long enough test",
            "value": f"{days:.1f} days",
            "need": f"at least {MIN_DAYS} days",
            "passed": days >= MIN_DAYS,
        },
        {
            "name": "Profitable after fees",
            "value": round(net, 2),
            "need": "above 0",
            "passed": net > 0,
        },
        {
            "name": "Profit factor",
            "value": None if profit_factor is None else ("no losses" if profit_factor == float("inf") else round(profit_factor, 2)),
            "need": f"at least {MIN_PROFIT_FACTOR}",
            "passed": profit_factor is not None and profit_factor >= MIN_PROFIT_FACTOR,
        },
        {
            "name": "Worst drop (max drawdown)",
            "value": f"{drawdown:.2f}%",
            "need": f"at most {MAX_DRAWDOWN_PCT:.0f}%",
            "passed": drawdown <= MAX_DRAWDOWN_PCT,
        },
    ]
    ready = all(check["passed"] for check in checks)
    return {
        "ready": ready,
        "checks": checks,
        "summary": (
            "Paper results clear every check. Review them before considering real money."
            if ready
            else "Not ready for real money: keep running on paper."
        ),
    }


def scorecard(trades: list[dict[str, Any]], max_drawdown_pct: float | None) -> dict[str, Any]:
    """``trades``: dicts with pnl (net of fees), strategy, symbol, opened_at, closed_at."""
    return {
        "by_strategy": _group(trades, "strategy"),
        "by_symbol": _group(trades, "symbol"),
        "readiness": readiness(trades, max_drawdown_pct),
    }
