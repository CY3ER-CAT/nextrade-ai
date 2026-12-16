from __future__ import annotations

import math
from typing import Any

import numpy as np


def _round(value: float | None, digits: int = 4) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def max_drawdown(equity_curve: list[float]) -> tuple[float, list[float]]:
    peak = -math.inf
    max_dd = 0.0
    drawdowns: list[float] = []
    for value in equity_curve:
        peak = max(peak, value)
        dd = (value - peak) / peak if peak > 0 else 0.0
        drawdowns.append(round(dd * 100, 4))
        max_dd = min(max_dd, dd)
    return round(abs(max_dd) * 100, 4), drawdowns


def sharpe_ratio(returns: list[float], periods_per_year: int = 252) -> float | None:
    if len(returns) < 2:
        return None
    array = np.asarray(returns, dtype=float)
    std = float(array.std(ddof=1))
    if std <= 0:
        return None
    return _round(float(array.mean() / std) * math.sqrt(periods_per_year), 3)


def sortino_ratio(returns: list[float], periods_per_year: int = 252) -> float | None:
    if len(returns) < 2:
        return None
    array = np.asarray(returns, dtype=float)
    downside = array[array < 0]
    if len(downside) == 0:
        return None
    downside_std = float(downside.std(ddof=1)) if len(downside) > 1 else float(abs(downside.mean()))
    if downside_std <= 0:
        return None
    return _round(float(array.mean() / downside_std) * math.sqrt(periods_per_year), 3)


def summarize_trades(
    trades: list[dict[str, Any]],
    equity_curve: list[float],
    initial_capital: float,
    periods_per_year: int = 252,
) -> dict[str, Any]:
    pnls = [float(trade.get("pnl", 0)) for trade in trades]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    final_equity = equity_curve[-1] if equity_curve else initial_capital
    total_return = (final_equity - initial_capital) / initial_capital * 100 if initial_capital else 0
    periods = max(1, len(equity_curve) - 1)
    annualized = None
    if initial_capital > 0 and final_equity > 0:
        try:
            annualized = ((final_equity / initial_capital) ** (periods_per_year / periods) - 1) * 100
        except OverflowError:  # a big gain over very few bars
            annualized = None
    rets = [
        (equity_curve[i] - equity_curve[i - 1]) / equity_curve[i - 1]
        for i in range(1, len(equity_curve))
        if equity_curve[i - 1] > 0
    ]
    dd, curve = max_drawdown(equity_curve)
    avg_win = float(np.mean(wins)) if wins else 0.0
    avg_loss = float(np.mean(losses)) if losses else 0.0
    win_rate = len(wins) / len(pnls) * 100 if pnls else 0.0
    expectancy = float(np.mean(pnls)) if pnls else 0.0
    return {
        "initial_capital": round(initial_capital, 2),
        "final_equity": round(final_equity, 2),
        "total_return_pct": _round(total_return, 3),
        "annualized_return_pct": _round(annualized, 3) if annualized is not None else None,
        "total_trades": len(pnls),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "win_rate_pct": _round(win_rate, 2),
        "profit_factor": _round(gross_profit / gross_loss, 3) if gross_loss > 0 else None,
        "max_drawdown_pct": dd,
        "drawdown_curve": curve,
        "sharpe_ratio": sharpe_ratio(rets, periods_per_year),
        "sortino_ratio": sortino_ratio(rets, periods_per_year),
        "average_win": _round(avg_win, 2),
        "average_loss": _round(avg_loss, 2),
        "expectancy": _round(expectancy, 2),
        "gross_profit": _round(gross_profit, 2),
        "gross_loss": _round(gross_loss, 2),
        "equity_curve": [round(value, 2) for value in equity_curve],
    }


def trade_statistics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    if not trades:
        return {
            "count": 0,
            "win_rate_pct": 0.0,
            "profit_factor": None,
            "average_pnl": 0.0,
            "best": 0.0,
            "worst": 0.0,
        }
    pnls = [float(trade.get("pnl", 0)) for trade in trades]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    return {
        "count": len(pnls),
        "win_rate_pct": round(len(wins) / len(pnls) * 100, 2),
        "profit_factor": round(sum(wins) / abs(sum(losses)), 3) if losses else None,
        "average_pnl": round(float(np.mean(pnls)), 2),
        "best": round(max(pnls), 2),
        "worst": round(min(pnls), 2),
    }
