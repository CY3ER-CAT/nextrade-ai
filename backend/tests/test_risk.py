from __future__ import annotations

from app.risk.engine import RiskLimits, evaluate_trade


BASE = dict(
    direction="BUY",
    price=100.0,
    stop_loss=95.0,
    take_profit=110.0,
    equity=100_000.0,
    cash=100_000.0,
    open_positions=0,
    current_exposure_value=0.0,
    symbol_exposure_value=0.0,
    daily_pnl=0.0,
    peak_equity=100_000.0,
)


def test_sane_trade_is_approved_and_sized_from_risk_budget() -> None:
    decision = evaluate_trade(**BASE)
    assert decision.approved is True
    assert decision.suggested_quantity > 0
    assert decision.risk_amount <= 1_000.0 + 1e-6
    assert decision.risk_reward == 2.0
    assert "All deterministic risk checks passed." in decision.reasons


def test_stop_loss_is_required() -> None:
    decision = evaluate_trade(**{**BASE, "stop_loss": None})
    assert decision.approved is False
    assert any("stop-loss" in reason.lower() for reason in decision.reasons)


def test_wrong_side_stop_is_rejected() -> None:
    decision = evaluate_trade(**{**BASE, "stop_loss": 102.0})
    assert decision.approved is False
    assert any("below the entry price" in reason for reason in decision.reasons)


def test_oversized_quantity_is_rejected() -> None:
    decision = evaluate_trade(**{**BASE, "requested_quantity": 1_000.0})
    assert decision.approved is False
    assert any("risk budget" in reason for reason in decision.reasons)


def test_daily_loss_limit_blocks_entries() -> None:
    decision = evaluate_trade(**{**BASE, "daily_pnl": -2_500.0})
    assert decision.approved is False
    assert any("Daily loss limit" in reason for reason in decision.reasons)


def test_drawdown_limit_blocks_entries() -> None:
    decision = evaluate_trade(**{**BASE, "equity": 88_000.0, "peak_equity": 100_000.0})
    assert decision.approved is False
    assert any("drawdown" in reason.lower() for reason in decision.reasons)


def test_exposure_and_concentration_limits_are_enforced() -> None:
    exposure = evaluate_trade(**{**BASE, "current_exposure_value": 60_000.0})
    assert exposure.approved is False
    assert any("exposure" in reason.lower() for reason in exposure.reasons)

    # An explicit size that breaks the limit is refused, never resized.
    held = {**BASE, "symbol_exposure_value": 24_500.0}
    concentration = evaluate_trade(**held, requested_quantity=50)
    assert concentration.approved is False
    assert any("concentration" in reason.lower() for reason in concentration.reasons)

    # An automatic size only fills the room that is left (0.5% of equity here).
    automatic = evaluate_trade(**held)
    assert automatic.approved is True
    assert automatic.checks["concentration_pct"] <= 25.0
    assert 0 < automatic.suggested_quantity <= 5.0


def test_halt_and_position_capacity_are_hard_blocks() -> None:
    halted = evaluate_trade(**{**BASE, "halted": True})
    assert halted.approved is False
    assert any("halted" in reason.lower() for reason in halted.reasons)

    full = evaluate_trade(**{**BASE, "open_positions": 5})
    assert full.approved is False
    assert any("Maximum open positions" in reason for reason in full.reasons)


def test_poor_risk_reward_is_rejected() -> None:
    decision = evaluate_trade(**{**BASE, "take_profit": 101.0})
    assert decision.approved is False
    assert any("Risk/reward" in reason for reason in decision.reasons)


def test_custom_limits_are_respected() -> None:
    limits = RiskLimits(max_risk_per_trade_pct=0.1, max_exposure_pct=10.0)
    decision = evaluate_trade(**{**BASE, "limits": limits})
    assert decision.risk_amount <= 100.0 + 1e-6
    assert decision.checks["max_risk_per_trade_pct"] == 0.1


def test_zero_equity_is_rejected() -> None:
    decision = evaluate_trade(**{**BASE, "equity": 0.0, "cash": 0.0, "peak_equity": 0.0})
    assert decision.approved is False
    assert any("equity" in reason.lower() for reason in decision.reasons)
