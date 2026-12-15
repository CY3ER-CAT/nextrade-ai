"""Autopilot: automatic exits and entries on the paper account.

Market data and the 20-agent analysis are stubbed so the tests run offline;
orders, positions, trades, the risk engine and (where noted) the real Judge
run unmodified.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.autopilot import engine as engine_module
from app.autopilot.engine import Autopilot, AutopilotConfig
from app.execution.simulator import submit_order
from app.models.entities import (
    AuditRecord,
    Instrument,
    Order,
    Portfolio,
    Position,
    Signal,
    Trade,
    User,
    Watchlist,
)
from app.services.judge_service import MasterTradeJudge

CONFIG = AutopilotConfig(enabled=True, use_ai_judge=False)


async def _setup(session, *, watch: bool = True):
    user = User(email="t@nextrade.ai", display_name="T")
    session.add(user)
    await session.flush()
    portfolio = Portfolio(user_id=user.id, cash=100_000, equity=100_000)
    instrument = Instrument(
        symbol="AAPL", name="Apple Inc.", asset_class="equity", provider_symbol="AAPL"
    )
    session.add_all([portfolio, instrument])
    await session.flush()
    if watch:
        session.add(Watchlist(user_id=user.id, instrument_id=instrument.id))
    await session.commit()
    return portfolio, instrument


def _quote(monkeypatch, price: float, *, age: int = 10, demo: bool = False) -> None:
    from app.market_data.service import market_data

    async def fake_quote(_instrument):
        return SimpleNamespace(is_demo=demo, price=price, freshness_seconds=age)

    monkeypatch.setattr(market_data, "quote", fake_quote)


def _analysis(monkeypatch, *, direction: str = "BUY", status: str = "approved") -> None:
    """Stub the 20-agent pipeline: persist a signal like the real supervisor."""
    from app.agents.supervisor import SupervisorAgent

    async def fake_analyze(self, session, symbol, timeframe="1d", quote=True, deep=True):
        instrument = await session.scalar(select(Instrument).where(Instrument.symbol == symbol))
        signal = Signal(
            instrument_id=instrument.id,
            direction=direction,
            timeframe=timeframe,
            entry_price=100.0,
            stop_loss=95.0,
            take_profit=110.0,
            confidence=0.7,
            status=status,
        )
        session.add(signal)
        await session.commit()
        return {"is_demo": False, "signal": {"id": signal.id}, "agent_outputs": {}}

    monkeypatch.setattr(SupervisorAgent, "analyze", fake_analyze)


async def _open_position(session, portfolio, instrument, *, stop=95.0, target=110.0) -> Order:
    order = await submit_order(
        session,
        portfolio=portfolio,
        instrument=instrument,
        side="BUY",
        quantity=10,
        stop_loss=stop,
        take_profit=target,
        market_price=100.0,
        reason="ema-crossover",
        timeframe="1d",
    )
    assert order.status == "FILLED"
    return order


# ── exits ──────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_sells_when_stop_loss_is_hit(db_session, monkeypatch) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await _open_position(db_session, portfolio, instrument)
    _quote(monkeypatch, 94.0)

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert len(report["exits"]) == 1
    assert "stop-loss hit" in report["exits"][0]["reason"]
    position = await db_session.scalar(select(Position))
    assert position.status == "CLOSED"
    trade = await db_session.scalar(select(Trade))
    assert trade.pnl < 0
    assert trade.strategy == "ema-crossover"
    assert trade.timeframe == "1d"
    assert trade.notes.startswith("autopilot exit: stop-loss hit")


@pytest.mark.asyncio
async def test_sells_when_take_profit_is_hit(db_session, monkeypatch) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await _open_position(db_session, portfolio, instrument)
    _quote(monkeypatch, 111.0)

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert "take-profit hit" in report["exits"][0]["reason"]
    trade = await db_session.scalar(select(Trade))
    assert trade.pnl > 0


@pytest.mark.asyncio
async def test_holds_between_stop_and_target(db_session, monkeypatch) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await _open_position(db_session, portfolio, instrument)
    _quote(monkeypatch, 102.0)

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert report["exits"] == []
    position = await db_session.scalar(select(Position))
    assert position.status == "OPEN"
    assert position.current_price == 102.0  # marked to market


@pytest.mark.asyncio
async def test_stale_quote_never_triggers_an_exit(db_session, monkeypatch) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await _open_position(db_session, portfolio, instrument)
    _quote(monkeypatch, 90.0, age=6 * 3600)  # market closed: 6 hours old

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert report["exits"] == []
    assert "min old" in report["decisions"][0]["why"]
    assert (await db_session.scalar(select(Position))).status == "OPEN"


# ── entries ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_buys_an_approved_signal_through_the_real_judge(db_session, monkeypatch) -> None:
    """End to end with the real deterministic Judge and the real risk engine."""
    portfolio, instrument = await _setup(db_session)
    _quote(monkeypatch, 100.0)
    _analysis(monkeypatch)

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert report["errors"] == []
    assert len(report["entries"]) == 1, report["decisions"]
    entry = report["entries"][0]
    assert entry["status"] == "FILLED"
    assert entry["quantity"] > 0
    position = await db_session.scalar(select(Position))
    assert position.stop_loss == 95.0
    assert position.take_profit == 110.0
    order = await db_session.get(Order, entry["order_id"])
    assert order.timeframe == "1d"
    signal = await db_session.get(Signal, entry["signal_id"])
    assert signal.status == "executed"
    audit = await db_session.scalar(
        select(AuditRecord).where(AuditRecord.action == "autopilot.entry")
    )
    assert audit is not None and audit.actor == "autopilot"


@pytest.mark.asyncio
async def test_ai_judge_waiting_blocks_the_entry(db_session, monkeypatch) -> None:
    portfolio, instrument = await _setup(db_session)
    _quote(monkeypatch, 100.0)
    _analysis(monkeypatch)

    async def waiting(self, **_kwargs):
        return SimpleNamespace(
            decision="WAITING",
            risk_approved=False,
            reason="Agents disagree.",
            risk_reasons=["Judge decision is WAITING."],
            signal_id=None,
        )

    monkeypatch.setattr(MasterTradeJudge, "receive_signal", waiting)

    report = await Autopilot().run_cycle(
        db_session, AutopilotConfig(enabled=True, use_ai_judge=True)
    )

    assert report["entries"] == []
    assert report["decisions"][0]["why"] == "judge: WAITING"
    assert await db_session.scalar(select(func.count()).select_from(Order)) == 0
    assert (await db_session.scalar(select(Signal))).status == "rejected"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("direction", "status", "why"),
    [("SELL", "approved", "long-only"), ("BUY", "inconclusive", "signal is inconclusive")],
)
async def test_skips_signals_it_must_not_trade(
    db_session, monkeypatch, direction, status, why
) -> None:
    await _setup(db_session)
    _quote(monkeypatch, 100.0)
    _analysis(monkeypatch, direction=direction, status=status)

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert report["entries"] == []
    assert why in report["decisions"][0]["why"]
    assert await db_session.scalar(select(func.count()).select_from(Order)) == 0


@pytest.mark.asyncio
async def test_does_not_buy_what_it_already_holds(db_session, monkeypatch) -> None:
    portfolio, instrument = await _setup(db_session)
    await _open_position(db_session, portfolio, instrument)
    _quote(monkeypatch, 102.0)

    async def must_not_analyze(*_args, **_kwargs):
        raise AssertionError("held symbol must not be analysed for entry")

    from app.agents.supervisor import SupervisorAgent

    monkeypatch.setattr(SupervisorAgent, "analyze", must_not_analyze)

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert report["entries"] == [] and report["errors"] == []


@pytest.mark.asyncio
async def test_halted_portfolio_does_nothing(db_session, monkeypatch) -> None:
    portfolio, instrument = await _setup(db_session)
    await _open_position(db_session, portfolio, instrument)
    portfolio.halted = True
    await db_session.commit()
    _quote(monkeypatch, 50.0)  # would hit the stop if the autopilot acted

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert report["skipped"] == "Paper trading is halted."
    assert (await db_session.scalar(select(Position))).status == "OPEN"


@pytest.mark.asyncio
async def test_one_failing_symbol_does_not_stop_the_cycle(db_session, monkeypatch) -> None:
    await _setup(db_session)
    _quote(monkeypatch, 100.0)
    from app.agents.supervisor import SupervisorAgent

    async def boom(*_args, **_kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(SupervisorAgent, "analyze", boom)

    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert report["errors"] == ["AAPL: RuntimeError: provider down"]
    assert report["finished_at"] is not None


# ── config and API ─────────────────────────────────────────────────────────────


def test_config_is_bounded_and_ignores_garbage() -> None:
    config = AutopilotConfig.from_dict(
        {"enabled": "yes", "interval_minutes": 0, "timeframe": "1m", "max_quote_age_minutes": "x"}
    )
    assert config.enabled is False
    assert config.interval_minutes == 1
    assert config.timeframe == "1d"
    assert config.max_quote_age_minutes == 30


def test_api_start_status_stop(client, monkeypatch) -> None:
    from app.core.config import settings

    calls: list[str] = []

    async def fake_cycle(self, session, config=None):
        calls.append("cycle")
        return {}

    monkeypatch.setattr(Autopilot, "run_cycle", fake_cycle)
    base = f"{settings.api_prefix}/autopilot"

    started = client.post(f"{base}/start")
    assert started.status_code == 200
    assert started.json()["config"]["enabled"] is True
    assert started.json()["paper_only"] is True

    updated = client.put(base, json={"interval_minutes": 5, "timeframe": "1h"})
    assert updated.json()["config"]["interval_minutes"] == 5
    assert updated.json()["config"]["timeframe"] == "1h"
    assert client.put(base, json={"interval_minutes": 0}).status_code == 422

    stopped = client.post(f"{base}/stop")
    assert stopped.json()["config"]["enabled"] is False
    assert stopped.json()["running"] is False
    assert client.get(base).json()["config"]["enabled"] is False
    assert engine_module.autopilot.running is False
