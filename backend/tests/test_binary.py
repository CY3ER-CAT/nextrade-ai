"""CALL/PUT signal engine: rules, backtest, learning, live engine, API.

Market data is synthetic and injected, so these tests are offline and
deterministic. The rules, backtester, learning and engine code run unmodified.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from app.binary import backtest as backtest_module
from app.binary import engine as engine_module
from app.binary.backtest import run_backtest, wilson_lower_bound
from app.binary.engine import BinaryConfig, BinaryEngine
from app.binary.learning import _status, learning_report
from app.binary.strategies import (
    WARMUP_BARS,
    Evaluation,
    break_even_win_rate,
    completed_bars,
    evaluate,
    indicator_frame,
)
from app.models.entities import BinarySignal, Setting

# ── helpers ───────────────────────────────────────────────────────────────────


def _walk(length: int, *, minutes: int, end: datetime, seed: int = 7) -> pd.DataFrame:
    """Random-walk OHLC bars whose last bar starts at ``end - minutes``."""
    rng = np.random.default_rng(seed)
    close = 100 + np.cumsum(rng.normal(0, 0.2, length))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) + rng.uniform(0.01, 0.15, length)
    low = np.minimum(open_, close) - rng.uniform(0.01, 0.15, length)
    start = end - timedelta(minutes=minutes * length)
    timestamps = pd.date_range(start, periods=length, freq=f"{minutes}min", tz="UTC")
    return pd.DataFrame({"timestamp": timestamps, "open": open_, "high": high, "low": low, "close": close, "volume": 0.0})


def _minute_floor(value: datetime) -> datetime:
    return value.replace(second=0, microsecond=0)


# ── rules ─────────────────────────────────────────────────────────────────────


def test_break_even_maths() -> None:
    assert break_even_win_rate(85) == pytest.approx(0.5405, abs=1e-4)
    assert break_even_win_rate(100) == pytest.approx(0.5)


def test_rules_never_look_ahead() -> None:
    """Evaluating bar i on the full history equals evaluating it with the future removed."""
    candles = _walk(400, minutes=5, end=datetime(2026, 1, 5, tzinfo=timezone.utc), seed=3)
    full = indicator_frame(candles)
    checked = 0
    for i in range(WARMUP_BARS + 5, 400, 7):
        truncated = indicator_frame(candles.iloc[: i + 1])
        a, b = evaluate(full, i), evaluate(truncated)
        assert (a.direction, a.strategy, a.confidence, a.regime) == (b.direction, b.strategy, b.confidence, b.regime), i
        checked += 1
    assert checked > 40


def test_rules_produce_both_directions_and_no_trade() -> None:
    candles = _walk(2000, minutes=5, end=datetime(2026, 1, 5, tzinfo=timezone.utc), seed=11)
    frame = indicator_frame(candles)
    directions = {evaluate(frame, i).direction for i in range(WARMUP_BARS, len(frame))}
    assert directions == {"CALL", "PUT", "NO_TRADE"}


def test_not_enough_history_is_no_trade() -> None:
    candles = _walk(30, minutes=5, end=datetime(2026, 1, 5, tzinfo=timezone.utc))
    assert evaluate(indicator_frame(candles)).direction == "NO_TRADE"


def test_completed_bars_drops_the_forming_bar() -> None:
    now = pd.Timestamp("2026-01-05 10:07:30", tz="UTC")
    bars = pd.DataFrame({"timestamp": pd.to_datetime(["2026-01-05 10:00", "2026-01-05 10:05"], utc=True)})
    assert len(completed_bars(bars, 5, now)) == 1  # 10:05 bar ends 10:10, still forming
    assert len(completed_bars(bars, 5, pd.Timestamp("2026-01-05 10:10", tz="UTC"))) == 2


# ── backtest ──────────────────────────────────────────────────────────────────


def test_backtest_execution_model(monkeypatch) -> None:
    candles = _walk(300, minutes=5, end=datetime(2026, 1, 5, tzinfo=timezone.utc))
    closes = candles["close"].to_numpy()
    calls = {}

    def fake_evaluate(frame, index=None):
        calls[index] = True
        if index in (100, 101, 150):  # 101 must be skipped: 100's signal is still running
            return Evaluation("CALL", "trend_pullback", 0.6, "trending", "test")
        return Evaluation("NO_TRADE", "", 0.0, "", "test")

    monkeypatch.setattr(backtest_module, "evaluate", fake_evaluate)
    result = run_backtest(candles, expiry_bars=2, payout_pct=80)

    assert 101 not in calls  # skipped while the first signal ran
    taken = [o["index"] for o in result["recent"]]
    assert taken == [100, 150]
    for outcome in result["recent"]:
        i = outcome["index"]
        assert outcome["entry"] == closes[i] and outcome["exit"] == closes[i + 2]
        expected = "TIE" if closes[i + 2] == closes[i] else ("WIN" if closes[i + 2] > closes[i] else "LOSS")
        assert outcome["result"] == expected
    overall = result["overall"]
    assert overall["net_units"] == pytest.approx(overall["wins"] * 0.8 - overall["losses"])
    assert result["break_even_pct"] == pytest.approx(55.56, abs=0.01)


def test_backtest_without_enough_signals_never_claims_an_edge() -> None:
    candles = _walk(400, minutes=5, end=datetime(2026, 1, 5, tzinfo=timezone.utc))
    result = run_backtest(candles)
    assert result["has_edge"] is False
    assert len(result["walk_forward"]) == 5


def test_wilson_lower_bound_is_conservative() -> None:
    assert wilson_lower_bound(6, 10) < 0.6
    assert wilson_lower_bound(600, 1000) > 0.56
    assert wilson_lower_bound(0, 0) == 0.0


# ── learning ──────────────────────────────────────────────────────────────────


def test_bucket_status_rules() -> None:
    be = break_even_win_rate(85)
    assert _status(["WIN"] * 5, be).status == "LEARNING"  # too few
    assert _status(["WIN", "LOSS"] * 20, be).status == "SUSPENDED"  # 50% < 54%
    assert _status(["WIN", "WIN", "LOSS"] * 25, be).status == "PROVEN"  # steady 67%
    # A good long record still suspends when the last 30 are bad.
    assert _status(["WIN"] * 50 + ["LOSS"] * 20, be).status == "SUSPENDED"
    # Recovers once the last 30 are back above break-even.
    assert _status(["LOSS"] * 30 + ["WIN"] * 25 + ["LOSS"] * 5, be).status != "SUSPENDED"


# ── live engine ───────────────────────────────────────────────────────────────


class FakeFeed:
    """Serves synthetic 5m and 1m candles that end at the current minute."""

    def __init__(self, now: datetime, *, demo: bool = False) -> None:
        self.now = _minute_floor(now)
        self.demo = demo
        self.minute_closes: dict[datetime, float] = {}

    async def __call__(self, symbol: str, timeframe: str, limit: int):
        if self.demo:
            return None
        if timeframe == "1m":
            bars = _walk(limit, minutes=1, end=self.now, seed=5)
            for ts, close in self.minute_closes.items():
                bars.loc[bars["timestamp"] == pd.Timestamp(ts), "close"] = close
            return bars
        return _walk(limit, minutes=5, end=self.now.replace(minute=self.now.minute - self.now.minute % 5), seed=9)


def _engine(monkeypatch, feed: FakeFeed, direction: str = "CALL") -> BinaryEngine:
    engine = BinaryEngine()
    monkeypatch.setattr(engine, "_candles", feed)
    monkeypatch.setattr(
        engine_module,
        "evaluate",
        lambda frame: Evaluation(direction, "trend_pullback", 0.62, "trending", "test setup", features={"rsi": 48.0}),
    )
    return engine


CONFIG = BinaryConfig(enabled=True, symbols=["EURUSD=X"], timeframes=["5m"], ai_review=False, alerts=True)


@pytest.mark.asyncio
async def test_engine_records_a_signal_and_alerts(db_session, monkeypatch, _no_live_alerts) -> None:
    from app.services.notifier import notifier

    feed = FakeFeed(datetime.now(timezone.utc))
    engine = _engine(monkeypatch, feed)

    result = await engine.tick(db_session, CONFIG)
    await notifier.drain()

    assert len(result["created"]) == 1
    signal = await db_session.get(BinarySignal, result["created"][0])
    assert signal.direction == "CALL" and signal.shadow is False and signal.status == "OPEN"
    assert signal.expiry_minutes == 5
    entry_time = signal.entry_time if signal.entry_time.tzinfo else signal.entry_time.replace(tzinfo=timezone.utc)
    assert entry_time == feed.now  # end of the last completed 1-minute bar
    assert any(title == "NEXTRADE signal: CALL EURUSD=X" for _, title, _ in _no_live_alerts)

    # Same candle again: not evaluated twice.
    assert (await engine.tick(db_session, CONFIG))["created"] == []


@pytest.mark.asyncio
async def test_engine_never_signals_on_simulated_data(db_session, monkeypatch) -> None:
    engine = _engine(monkeypatch, FakeFeed(datetime.now(timezone.utc), demo=True))
    assert (await engine.tick(db_session, CONFIG))["created"] == []
    assert list(await db_session.scalars(select(BinarySignal))) == []


@pytest.mark.asyncio
async def test_ai_veto_makes_a_shadow_signal_without_alert(db_session, monkeypatch, _no_live_alerts) -> None:
    from app.services.notifier import notifier

    async def veto(*_args, **_kwargs):
        return "NO_TRADE", "momentum fading"

    monkeypatch.setattr(engine_module, "ai_review", veto)
    engine = _engine(monkeypatch, FakeFeed(datetime.now(timezone.utc)))

    config = BinaryConfig(enabled=True, symbols=["EURUSD=X"], timeframes=["5m"], ai_review=True, alerts=True)
    result = await engine.tick(db_session, config)
    await notifier.drain()

    signal = await db_session.get(BinarySignal, result["created"][0])
    assert signal.shadow is True and signal.ai_decision == "NO_TRADE"
    assert "AI reviewer" in signal.shadow_reason
    assert not any("signal" in title for _, title, _ in _no_live_alerts)


@pytest.mark.asyncio
async def test_ai_failure_keeps_the_rule_signal(db_session, monkeypatch) -> None:
    async def broken(*_args, **_kwargs):
        raise RuntimeError("usage limit")

    monkeypatch.setattr(engine_module, "ai_review", broken)
    engine = _engine(monkeypatch, FakeFeed(datetime.now(timezone.utc)))
    config = BinaryConfig(enabled=True, symbols=["EURUSD=X"], timeframes=["5m"], ai_review=True)

    result = await engine.tick(db_session, config)

    signal = await db_session.get(BinarySignal, result["created"][0])
    assert signal.shadow is False and signal.ai_decision == "ERROR"


@pytest.mark.asyncio
async def test_suspended_strategy_signals_are_shadow(db_session, monkeypatch) -> None:
    past = datetime.now(timezone.utc) - timedelta(days=2)
    for k in range(30):  # 30 straight losses for this bucket
        db_session.add(
            BinarySignal(
                symbol="EURUSD=X", timeframe="5m", expiry_minutes=5, direction="CALL", strategy="trend_pullback",
                confidence=0.6, entry_price=1.0, entry_time=past + timedelta(minutes=10 * k),
                expiry_at=past + timedelta(minutes=10 * k + 5), status="LOSS", exit_price=0.9,
            )
        )
    await db_session.commit()
    engine = _engine(monkeypatch, FakeFeed(datetime.now(timezone.utc)))

    result = await engine.tick(db_session, CONFIG)

    signal = await db_session.get(BinarySignal, result["created"][0])
    assert signal.shadow is True and "suspended" in signal.shadow_reason


@pytest.mark.asyncio
async def test_resolution_win_loss_and_void(db_session, monkeypatch) -> None:
    now = _minute_floor(datetime.now(timezone.utc))
    expiry = now - timedelta(minutes=3)
    feed = FakeFeed(now)
    feed.minute_closes[expiry - timedelta(minutes=1)] = 1.2000  # bar ending at expiry
    engine = _engine(monkeypatch, feed)
    signals = [
        BinarySignal(symbol="EURUSD=X", timeframe="5m", expiry_minutes=5, direction="CALL", strategy="s",
                     confidence=0.6, entry_price=1.1000, entry_time=expiry - timedelta(minutes=5), expiry_at=expiry),
        BinarySignal(symbol="EURUSD=X", timeframe="5m", expiry_minutes=5, direction="PUT", strategy="s",
                     confidence=0.6, entry_price=1.1000, entry_time=expiry - timedelta(minutes=5), expiry_at=expiry),
        BinarySignal(symbol="EURUSD=X", timeframe="5m", expiry_minutes=5, direction="CALL", strategy="s",
                     confidence=0.6, entry_price=1.2000, entry_time=expiry - timedelta(minutes=5), expiry_at=expiry),
        # Far in the past, outside the 1-minute history: becomes VOID.
        BinarySignal(symbol="EURUSD=X", timeframe="5m", expiry_minutes=5, direction="CALL", strategy="s",
                     confidence=0.6, entry_price=1.1, entry_time=now - timedelta(days=3), expiry_at=now - timedelta(days=3)),
        # Not yet due.
        BinarySignal(symbol="EURUSD=X", timeframe="5m", expiry_minutes=5, direction="CALL", strategy="s",
                     confidence=0.6, entry_price=1.1, entry_time=now, expiry_at=now + timedelta(minutes=5)),
    ]
    db_session.add_all(signals)
    await db_session.commit()

    await engine.resolve_due(db_session)

    statuses = [s.status for s in signals]
    assert statuses == ["WIN", "LOSS", "TIE", "VOID", "OPEN"]
    assert signals[0].exit_price == pytest.approx(1.2)


@pytest.mark.asyncio
async def test_learning_report_measures_ai_value(db_session) -> None:
    now = datetime.now(timezone.utc)

    def make(status, ai, shadow):
        return BinarySignal(symbol="EURUSD=X", timeframe="5m", expiry_minutes=5, direction="CALL", strategy="s",
                            confidence=0.65, entry_price=1, entry_time=now, expiry_at=now, status=status,
                            ai_decision=ai, shadow=shadow)

    db_session.add_all([make("WIN", "TAKE", False), make("LOSS", "TAKE", False), make("LOSS", "NO_TRADE", True)])
    await db_session.commit()

    report = await learning_report(db_session, 85.0)

    assert report["live"]["decided"] == 2 and report["live"]["win_rate_pct"] == 50.0
    assert report["all_rules"]["decided"] == 3
    assert report["ai_review"]["vetoed"]["win_rate_pct"] == 0.0
    assert report["calibration"][0]["name"] == "60-70%"


def test_config_is_bounded() -> None:
    config = BinaryConfig.from_dict(
        {"symbols": ["eurusd=x", "bad symbol!", "EURUSD=X"], "timeframes": ["2h"], "payout_pct": 500, "expiry_candles": 0}
    )
    assert config.symbols == ["EURUSD=X"]
    assert config.timeframes == ["5m"]
    assert config.payout_pct == 100 and config.expiry_candles == 1


def test_api_status_update_and_quotex(client) -> None:
    from app.core.config import settings

    base = f"{settings.api_prefix}/binary"
    body = client.get(base).json()
    assert body["running"] is False and body["quotex"]["connected"] is False
    updated = client.put(base, json={"payout_pct": 80, "timeframes": ["1m", "5m"]}).json()
    assert updated["config"]["payout_pct"] == 80 and updated["break_even_pct"] == pytest.approx(55.56, abs=0.01)
    assert client.put(base, json={"timeframes": ["2h"]}).status_code == 422
    assert client.post(f"{base}/backtest", json={"symbol": "bad symbol"}).status_code == 422
    assert client.get(f"{base}/signals").json() == {"signals": []}
    assert "break_even_pct" in client.get(f"{base}/stats").json()
    client.put(base, json={"payout_pct": 85, "timeframes": ["5m"]})
