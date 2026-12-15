"""Paper accounting: realized P&L is net of both the buy and the sell fee."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.execution.simulator import submit_order
from app.models.entities import Order, Trade
from tests.test_autopilot import _setup


@pytest.mark.asyncio
async def test_round_trip_profit_equals_cash_change(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    cash_before = portfolio.cash

    await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=10, market_price=100.0)
    await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="SELL", quantity=10, market_price=110.0)
    await db_session.commit()

    trade = await db_session.scalar(select(Trade))
    orders = list(await db_session.scalars(select(Order).order_by(Order.id)))
    fees_paid = sum(order.fees for order in orders)

    # The books balance: what the trade says it made is what cash gained.
    assert trade.pnl == pytest.approx(portfolio.cash - cash_before, abs=0.02)
    assert portfolio.realized_pnl == pytest.approx(portfolio.cash - cash_before, abs=0.02)
    # Trade fees are both sides.
    assert trade.fees == pytest.approx(fees_paid, abs=1e-3)  # order fees are stored to 4 dp
    gross = (trade.exit_price - trade.entry_price) * trade.quantity
    assert trade.pnl == pytest.approx(gross - fees_paid, abs=1e-3)
    assert settings.paper_fee_bps > 0  # otherwise the test proves nothing
