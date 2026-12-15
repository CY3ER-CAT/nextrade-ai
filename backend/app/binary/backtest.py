"""Backtest the CALL/PUT rules on historical candles with payout maths.

Execution model (matches the live engine):
- a signal is taken at the close of the bar it appears on;
- it expires ``expiry_bars`` bars later, at that bar's close;
- CALL wins if the exit is above the entry, PUT if below; equal is a tie
  (stake returned, excluded from the win rate);
- one open signal at a time per asset, as live;
- a win pays ``payout_pct`` of the stake, a loss costs the whole stake.

No rule parameter is fitted, so the out-of-sample split and walk-forward
folds are honest consistency checks rather than tuning targets.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import pandas as pd

from app.binary.strategies import WARMUP_BARS, break_even_win_rate, evaluate, indicator_frame

MIN_PROVEN_SAMPLES = 30


def wilson_lower_bound(wins: int, total: int, z: float = 1.96) -> float:
    """95% lower confidence bound of a win rate (conservative with few samples)."""
    if total == 0:
        return 0.0
    phat = wins / total
    denominator = 1 + z * z / total
    centre = phat + z * z / (2 * total)
    margin = z * math.sqrt(phat * (1 - phat) / total + z * z / (4 * total * total))
    return (centre - margin) / denominator


def summarize(outcomes: list[dict[str, Any]], payout_pct: float) -> dict[str, Any]:
    wins = sum(1 for o in outcomes if o["result"] == "WIN")
    losses = sum(1 for o in outcomes if o["result"] == "LOSS")
    ties = sum(1 for o in outcomes if o["result"] == "TIE")
    decided = wins + losses
    payout = payout_pct / 100.0
    net = wins * payout - losses  # in units of one stake
    streak = worst = 0
    for outcome in outcomes:
        if outcome["result"] == "LOSS":
            streak += 1
            worst = max(worst, streak)
        elif outcome["result"] == "WIN":
            streak = 0
    return {
        "signals": len(outcomes),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "win_rate_pct": round(wins / decided * 100, 2) if decided else None,
        "win_rate_lower_95_pct": round(wilson_lower_bound(wins, decided) * 100, 2) if decided else None,
        "net_units": round(net, 2),
        "return_per_signal_pct": round(net / decided * 100, 2) if decided else None,
        "worst_losing_streak": worst,
    }


def run_backtest(
    candles: pd.DataFrame,
    *,
    expiry_bars: int = 1,
    payout_pct: float = 85.0,
    folds: int = 5,
    oos_fraction: float = 0.3,
) -> dict[str, Any]:
    frame = indicator_frame(candles)
    n = len(frame)
    outcomes: list[dict[str, Any]] = []
    i = WARMUP_BARS
    while i < n - expiry_bars:
        evaluation = evaluate(frame, i)
        if evaluation.direction == "NO_TRADE":
            i += 1
            continue
        entry = float(frame["close"].iloc[i])
        exit_ = float(frame["close"].iloc[i + expiry_bars])
        if exit_ == entry:
            result = "TIE"
        elif (exit_ > entry) == (evaluation.direction == "CALL"):
            result = "WIN"
        else:
            result = "LOSS"
        outcomes.append(
            {
                "index": i,
                "time": str(frame["timestamp"].iloc[i]),
                "direction": evaluation.direction,
                "strategy": evaluation.strategy,
                "regime": evaluation.regime,
                "confidence": evaluation.confidence,
                "entry": entry,
                "exit": exit_,
                "result": result,
            }
        )
        i += expiry_bars  # one open signal at a time, as live

    break_even = break_even_win_rate(payout_pct)
    overall = summarize(outcomes, payout_pct)

    split_at = WARMUP_BARS + int((n - WARMUP_BARS) * (1 - oos_fraction))
    in_sample = summarize([o for o in outcomes if o["index"] < split_at], payout_pct)
    out_of_sample = summarize([o for o in outcomes if o["index"] >= split_at], payout_pct)

    fold_rows = []
    span = max(1, (n - WARMUP_BARS) // max(folds, 1))
    for k in range(folds):
        start, end = WARMUP_BARS + k * span, WARMUP_BARS + (k + 1) * span if k < folds - 1 else n
        fold = summarize([o for o in outcomes if start <= o["index"] < end], payout_pct)
        fold_rows.append({"fold": k + 1, "from": str(frame["timestamp"].iloc[min(start, n - 1)]), **fold})

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    regimes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for outcome in outcomes:
        grouped[outcome["strategy"]].append(outcome)
        regimes[outcome["regime"]].append(outcome)

    oos_decided = out_of_sample["wins"] + out_of_sample["losses"]
    has_edge = (
        oos_decided >= MIN_PROVEN_SAMPLES
        and wilson_lower_bound(out_of_sample["wins"], oos_decided) > break_even
    )
    profitable_folds = sum(1 for row in fold_rows if row["net_units"] > 0)
    if has_edge:
        verdict = "Out-of-sample win rate is above break-even with 95% confidence. Still paper-test it live."
    elif oos_decided < MIN_PROVEN_SAMPLES:
        verdict = f"Not enough out-of-sample signals ({oos_decided}) to judge. Use more history or another timeframe."
    else:
        verdict = "No proven edge: the out-of-sample win rate is not reliably above break-even. Do not trade this."
    return {
        "bars": n,
        "first_bar": str(frame["timestamp"].iloc[0]) if n else None,
        "last_bar": str(frame["timestamp"].iloc[-1]) if n else None,
        "expiry_bars": expiry_bars,
        "payout_pct": payout_pct,
        "break_even_pct": round(break_even * 100, 2),
        "overall": overall,
        "in_sample": in_sample,
        "out_of_sample": out_of_sample,
        "walk_forward": fold_rows,
        "profitable_folds": profitable_folds,
        "by_strategy": {name: summarize(rows, payout_pct) for name, rows in sorted(grouped.items())},
        "by_regime": {name: summarize(rows, payout_pct) for name, rows in sorted(regimes.items())},
        "has_edge": has_edge,
        "verdict": verdict,
        "recent": outcomes[-50:],
    }
