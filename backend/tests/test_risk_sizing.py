"""Automatic position sizing must fit every limit, not only the 1% risk rule."""
from __future__ import annotations

import pytest

from app.autopilot.engine import Autopilot
from app.risk.engine import RiskLimits, evaluate_trade
from tests.test_autopilot import CONFIG, _analysis, _quote, _setup


def _trade(**overrides):
    values = dict(
        direction="BUY", price=100.0, stop_loss=99.0, take_profit=102.0, equity=100_000.0, cash=100_000.0,
        open_positions=0, current_exposure_value=0.0, symbol_exposure_value=0.0, daily_pnl=0.0,
        peak_equity=100_000.0, limits=RiskLimits(),
    )
    return evaluate_trade(**{**values, **overrides})


def test_tight_stop_is_sized_down_to_the_concentration_limit() -> None:
    result = _trade()  # 1% risk alone would be 1,000 units = the whole account
    assert result.approved, result.reasons
    assert result.suggested_quantity == pytest.approx(250, abs=0.001)  # 25% of equity
    assert result.risk_pct <= 1.0


def test_wide_stop_still_uses_the_risk_budget() -> None:
    result = _trade(stop_loss=90.0, take_profit=120.0)
    assert result.approved and result.suggested_quantity == pytest.approx(100)


def test_remaining_exposure_and_cash_also_cap_the_size() -> None:
    exposure = _trade(current_exposure_value=50_000.0)
    assert exposure.approved and exposure.suggested_quantity == pytest.approx(100, abs=0.001)
    cash = _trade(cash=5_000.0)
    assert cash.approved and 49 < cash.suggested_quantity < 50  # leaves room for fees


def test_no_room_left_is_refused() -> None:
    assert not _trade(symbol_exposure_value=25_000.0, current_exposure_value=25_000.0).approved
    assert not _trade(current_exposure_value=60_000.0).approved


def test_explicit_quantity_is_still_checked_strictly() -> None:
    result = _trade(requested_quantity=900)
    assert not result.approved
    assert any("concentration" in reason for reason in result.reasons)


@pytest.mark.asyncio
async def test_autopilot_buys_with_a_tight_stop(db_session, monkeypatch) -> None:
    from sqlalchemy import select

    from app.agents.supervisor import SupervisorAgent
    from app.models.entities import Position, Signal

    portfolio, _ = await _setup(db_session)
    _quote(monkeypatch, 100.0)
    _analysis(monkeypatch)
    stubbed = SupervisorAgent.analyze

    async def tight(self, session, *args, **kwargs):
        result = await stubbed(self, session, *args, **kwargs)
        signal = await session.get(Signal, result["signal"]["id"])
        signal.stop_loss, signal.take_profit = 99.0, 102.0
        await session.commit()
        return result

    monkeypatch.setattr(SupervisorAgent, "analyze", tight)
    report = await Autopilot().run_cycle(db_session, CONFIG)

    assert len(report["entries"]) == 1, report["decisions"]
    position = await db_session.scalar(select(Position))
    assert 24_000 < position.quantity * position.avg_entry < 25_100
    assert portfolio.cash > 0
