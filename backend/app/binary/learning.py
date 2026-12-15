"""Self-learning from measured outcomes.

Everything is derived from resolved signals in the database; there is no
hidden state and no rule rewrites itself. For each bucket
(asset, timeframe, strategy):

- LEARNING  : fewer than 30 decided signals, or not yet proven;
- PROVEN    : the 95% lower bound of its win rate is above break-even;
- SUSPENDED : its last 30 decided signals won less than break-even.
  New signals in a suspended bucket are recorded as *shadow* signals (not
  shown as actionable, not alerted) and still resolved, so the bucket comes
  back automatically once its recent record recovers.

Shadow signals count in bucket statistics because they are the same rule
firing; the AI's value is measured separately by comparing the signals it
approved with the ones it vetoed.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.binary.backtest import MIN_PROVEN_SAMPLES, wilson_lower_bound
from app.binary.strategies import break_even_win_rate
from app.models.entities import BinarySignal

RECENT_WINDOW = 30
DRIFT_MIN_SAMPLES = 40
DRIFT_DROP_PTS = 15.0
DECIDED = ("WIN", "LOSS")


@dataclass(slots=True)
class BucketStatus:
    status: str  # LEARNING | PROVEN | SUSPENDED
    decided: int
    wins: int
    win_rate: float | None
    recent_win_rate: float | None

    def describe(self) -> str:
        if self.win_rate is None:
            return f"{self.status.lower()}: no results yet"
        return f"{self.status.lower()}: won {self.win_rate * 100:.0f}% of {self.decided}"


def _status(results: list[str], break_even: float) -> BucketStatus:
    """``results``: WIN/LOSS in chronological order."""
    decided = len(results)
    wins = results.count("WIN")
    recent = results[-RECENT_WINDOW:]
    recent_rate = recent.count("WIN") / len(recent) if recent else None
    if len(recent) >= RECENT_WINDOW and recent_rate is not None and recent_rate < break_even:
        status = "SUSPENDED"
    elif decided >= MIN_PROVEN_SAMPLES and wilson_lower_bound(wins, decided) > break_even:
        status = "PROVEN"
    else:
        status = "LEARNING"
    return BucketStatus(status, decided, wins, wins / decided if decided else None, recent_rate)


async def bucket_status(
    session: AsyncSession, symbol: str, timeframe: str, strategy: str, payout_pct: float
) -> BucketStatus:
    results = list(
        await session.scalars(
            select(BinarySignal.status)
            .where(
                BinarySignal.symbol == symbol,
                BinarySignal.timeframe == timeframe,
                BinarySignal.strategy == strategy,
                BinarySignal.status.in_(DECIDED),
            )
            .order_by(BinarySignal.entry_time)
        )
    )
    return _status(results, break_even_win_rate(payout_pct))


def _rate_row(name: str, signals: list[BinarySignal], payout_pct: float) -> dict[str, Any]:
    decided = [s for s in signals if s.status in DECIDED]
    wins = sum(1 for s in decided if s.status == "WIN")
    payout = payout_pct / 100.0
    return {
        "name": name,
        "signals": len(signals),
        "decided": len(decided),
        "wins": wins,
        "win_rate_pct": round(wins / len(decided) * 100, 1) if decided else None,
        "win_rate_lower_95_pct": round(wilson_lower_bound(wins, len(decided)) * 100, 1) if decided else None,
        "net_units": round(wins * payout - (len(decided) - wins), 2),
    }


async def learning_report(session: AsyncSession, payout_pct: float) -> dict[str, Any]:
    signals = list(
        await session.scalars(
            select(BinarySignal).where(BinarySignal.status != "OPEN").order_by(BinarySignal.entry_time)
        )
    )
    break_even = break_even_win_rate(payout_pct)
    live = [s for s in signals if not s.shadow]

    buckets: dict[tuple[str, str, str], list[BinarySignal]] = defaultdict(list)
    for signal in signals:
        buckets[(signal.symbol, signal.timeframe, signal.strategy)].append(signal)
    bucket_rows = []
    for (symbol, timeframe, strategy), rows in sorted(buckets.items()):
        results = [s.status for s in rows if s.status in DECIDED]
        status = _status(results, break_even)
        drift = None
        if len(results) >= DRIFT_MIN_SAMPLES:
            earlier, recent = results[:-20], results[-20:]
            earlier_rate = earlier.count("WIN") / len(earlier) * 100
            recent_rate = recent.count("WIN") / len(recent) * 100
            if earlier_rate - recent_rate >= DRIFT_DROP_PTS:
                drift = f"recent 20 won {recent_rate:.0f}% vs {earlier_rate:.0f}% before"
        bucket_rows.append(
            {
                **_rate_row(f"{symbol} {timeframe} {strategy}", rows, payout_pct),
                "symbol": symbol,
                "timeframe": timeframe,
                "strategy": strategy,
                "status": status.status,
                "recent_win_rate_pct": round(status.recent_win_rate * 100, 1) if status.recent_win_rate is not None else None,
                "drift": drift,
            }
        )

    def group(items: list[BinarySignal], key) -> list[dict[str, Any]]:
        grouped: dict[str, list[BinarySignal]] = defaultdict(list)
        for item in items:
            grouped[key(item)].append(item)
        return [_rate_row(name, rows, payout_pct) for name, rows in sorted(grouped.items())]

    def confidence_band(signal: BinarySignal) -> str:
        low = int(signal.confidence * 10) * 10
        return f"{low}-{low + 10}%"

    reviewed = [s for s in signals if s.ai_decision in {"TAKE", "NO_TRADE"}]
    return {
        "break_even_pct": round(break_even * 100, 2),
        "payout_pct": payout_pct,
        "live": _rate_row("Live signals", live, payout_pct),
        "all_rules": _rate_row("All rule signals (incl. shadow)", signals, payout_pct),
        "buckets": bucket_rows,
        "by_symbol": group(live, lambda s: s.symbol),
        "by_timeframe": group(live, lambda s: s.timeframe),
        "by_strategy": group(signals, lambda s: s.strategy),
        "by_regime": group(signals, lambda s: s.regime or "unknown"),
        "calibration": group(signals, confidence_band),
        "ai_review": {
            "approved": _rate_row("AI said take", [s for s in reviewed if s.ai_decision == "TAKE"], payout_pct),
            "vetoed": _rate_row("AI said no trade", [s for s in reviewed if s.ai_decision == "NO_TRADE"], payout_pct),
        },
    }
