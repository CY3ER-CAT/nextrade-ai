"""F8: trades carry the timeframe of the signal that opened them.

Covers the model, the simulator fill path, the Judge's historical queries and
the in-place upgrade of an older local database.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.database.session import _add_missing_columns
from app.execution.simulator import submit_order
from app.models.entities import Instrument, Order, Portfolio, Trade
from app.services.judge_service import MasterTradeJudge


async def _instrument(session, symbol: str = "AAPL") -> Instrument:
    instrument = Instrument(
        symbol=symbol, name=f"{symbol} Inc.", asset_class="equity", provider_symbol=symbol
    )
    session.add(instrument)
    await session.flush()
    return instrument


async def _trade(session, instrument: Instrument, *, timeframe: str | None, pnl: float) -> Trade:
    trade = Trade(
        portfolio_id=1,
        instrument_id=instrument.id,
        side="LONG",
        quantity=1.0,
        entry_price=100.0,
        exit_price=100.0 + pnl,
        pnl=pnl,
        opened_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        closed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
        strategy="ema-crossover",
        timeframe=timeframe,
        is_simulated=True,
    )
    session.add(trade)
    await session.flush()
    return trade


@pytest.mark.asyncio
async def test_f8_historical_trades_filter_by_timeframe(db_session) -> None:
    instrument = await _instrument(db_session)
    await _trade(db_session, instrument, timeframe="1d", pnl=5.0)
    await _trade(db_session, instrument, timeframe="1h", pnl=-5.0)

    trades = await MasterTradeJudge(db_session)._get_historical_trades(
        instrument.id, "ema-crossover", "1d"
    )

    assert [t["timeframe"] for t in trades] == ["1d"]


@pytest.mark.asyncio
async def test_f8_losing_trades_filter_by_timeframe(db_session) -> None:
    instrument = await _instrument(db_session)
    await _trade(db_session, instrument, timeframe="1d", pnl=-3.0)
    await _trade(db_session, instrument, timeframe="1h", pnl=-4.0)

    losses = await MasterTradeJudge(db_session)._get_losing_trades(
        instrument.id, "ema-crossover", "1h"
    )

    assert [(t["timeframe"], t["pnl"]) for t in losses] == [("1h", -4.0)]


@pytest.mark.asyncio
async def test_f8_unknown_timeframe_trades_stay_visible(db_session) -> None:
    """Legacy rows (NULL timeframe) must not silently disappear from history."""
    instrument = await _instrument(db_session)
    await _trade(db_session, instrument, timeframe=None, pnl=2.0)

    trades = await MasterTradeJudge(db_session)._get_historical_trades(
        instrument.id, "ema-crossover", "1d"
    )

    assert len(trades) == 1
    assert trades[0]["timeframe"] is None


@pytest.mark.asyncio
async def test_f8_closed_trade_inherits_entry_order_timeframe(db_session) -> None:
    instrument = await _instrument(db_session)
    portfolio = Portfolio(user_id=1, cash=100_000, equity=100_000)
    db_session.add(portfolio)
    await db_session.flush()

    buy = await submit_order(
        db_session,
        portfolio=portfolio,
        instrument=instrument,
        side="BUY",
        quantity=10,
        market_price=100.0,
        reason="ema-crossover",
        timeframe="4h",
    )
    assert buy.status == "FILLED"
    assert buy.timeframe == "4h"

    sell = await submit_order(
        db_session,
        portfolio=portfolio,
        instrument=instrument,
        side="SELL",
        quantity=10,
        market_price=105.0,
        reason="position close",
    )
    assert sell.status == "FILLED"

    trade = await db_session.scalar(select(Trade).where(Trade.instrument_id == instrument.id))
    assert trade is not None
    assert trade.timeframe == "4h"
    assert trade.strategy == "ema-crossover"


@pytest.mark.asyncio
async def test_f8_manual_order_has_no_invented_timeframe(db_session) -> None:
    instrument = await _instrument(db_session)
    portfolio = Portfolio(user_id=1, cash=100_000, equity=100_000)
    db_session.add(portfolio)
    await db_session.flush()

    order = await submit_order(
        db_session,
        portfolio=portfolio,
        instrument=instrument,
        side="BUY",
        quantity=1,
        market_price=100.0,
        reason="manual",
    )

    stored = await db_session.get(Order, order.id)
    assert stored.timeframe is None


@pytest.mark.asyncio
async def test_f8_migration_adds_missing_columns_to_old_database(tmp_path) -> None:
    """An older database without the timeframe columns is upgraded in place."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'old.db').as_posix()}", poolclass=NullPool
    )
    async with engine.begin() as connection:
        await connection.execute(text("CREATE TABLE orders (id INTEGER PRIMARY KEY, side TEXT)"))
        await connection.execute(text("CREATE TABLE trades (id INTEGER PRIMARY KEY, pnl REAL)"))
        await connection.execute(text("INSERT INTO trades (id, pnl) VALUES (1, -2.5)"))

        await _add_missing_columns(connection)
        await _add_missing_columns(connection)  # idempotent: second run is a no-op

        for table in ("orders", "trades"):
            rows = await connection.execute(text(f"PRAGMA table_info({table})"))
            assert "timeframe" in {row[1] for row in rows.fetchall()}
        kept = await connection.execute(text("SELECT id, pnl, timeframe FROM trades"))
        assert kept.fetchall() == [(1, -2.5, None)]
    await engine.dispose()
