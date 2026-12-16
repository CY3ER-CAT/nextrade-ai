from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings


@dataclass(slots=True)
class RiskLimits:
    max_risk_per_trade_pct: float = 1.0
    max_daily_loss_pct: float = 2.0
    max_drawdown_pct: float = 10.0
    max_open_positions: int = 5
    max_exposure_pct: float = 60.0
    max_concentration_pct: float = 25.0
    max_leverage: float = 1.0

    @classmethod
    def from_settings(cls, overrides: dict[str, Any] | None = None) -> "RiskLimits":
        values = dict(settings.risk)
        for key, value in (overrides or {}).items():
            # A malformed stored value must never loosen or disable a limit.
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
                values[key] = value
        return cls(
            max_risk_per_trade_pct=float(values.get("max_risk_per_trade_pct", 1.0)),
            max_daily_loss_pct=float(values.get("max_daily_loss_pct", 2.0)),
            max_drawdown_pct=float(values.get("max_drawdown_pct", 10.0)),
            max_open_positions=int(values.get("max_open_positions", 5)),
            max_exposure_pct=float(values.get("max_exposure_pct", 60.0)),
            max_concentration_pct=float(values.get("max_concentration_pct", 25.0)),
            max_leverage=float(values.get("max_leverage", 1.0)),
        )


@dataclass(slots=True)
class RiskDecision:
    approved: bool
    reasons: list[str] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)
    suggested_quantity: float = 0.0
    risk_amount: float = 0.0
    risk_pct: float = 0.0
    risk_reward: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "approved": self.approved,
            "reasons": self.reasons,
            "checks": self.checks,
            "suggested_quantity": round(self.suggested_quantity, 6),
            "risk_amount": round(self.risk_amount, 2),
            "risk_pct": round(self.risk_pct, 4),
            "risk_reward": self.risk_reward,
        }


def evaluate_trade(
    *,
    direction: str,
    price: float,
    stop_loss: float | None,
    take_profit: float | None,
    equity: float,
    cash: float,
    open_positions: int,
    current_exposure_value: float,
    symbol_exposure_value: float,
    daily_pnl: float,
    peak_equity: float,
    requested_quantity: float | None = None,
    halted: bool = False,
    limits: RiskLimits | None = None,
) -> RiskDecision:
    """Deterministic pre-trade risk evaluation.

    The LLM never controls these limits and never approves its own trades.
    """
    limits = limits or RiskLimits.from_settings()
    reasons: list[str] = []
    checks: dict[str, Any] = {}
    approved = True

    def reject(message: str) -> None:
        nonlocal approved
        approved = False
        reasons.append(message)

    checks["halted"] = halted
    if halted:
        reject("Paper trading is halted by an authorised manual control.")

    checks["price"] = price
    if not math.isfinite(price) or price <= 0:
        reject("Price is invalid.")

    per_share_risk = None
    if stop_loss is None or stop_loss <= 0:
        reject("A valid stop-loss is required before any order is approved.")
    else:
        per_share_risk = abs(price - stop_loss)
        checks["per_share_risk"] = round(per_share_risk, 4)
        if per_share_risk <= 0:
            reject("Stop-loss must differ from the entry price.")
        if direction == "BUY" and stop_loss >= price:
            reject("Stop-loss must be below the entry price for a long position.")
        if direction == "SELL" and stop_loss <= price:
            reject("Stop-loss must be above the entry price for a short position.")

    checks["equity"] = round(equity, 2)
    checks["cash"] = round(cash, 2)
    if equity <= 0:
        reject("Account equity is not positive.")
    if cash <= 0 and direction == "BUY":
        reject("No available cash for a long entry.")

    daily_loss_limit = equity * limits.max_daily_loss_pct / 100
    checks["daily_pnl"] = round(daily_pnl, 2)
    checks["daily_loss_limit"] = round(daily_loss_limit, 2)
    if daily_pnl <= -daily_loss_limit:
        reject(
            f"Daily loss limit reached: {round(daily_pnl, 2)} vs limit {-round(daily_loss_limit, 2)}."
        )

    drawdown_pct = ((peak_equity - equity) / peak_equity * 100) if peak_equity > 0 else 0.0
    checks["drawdown_pct"] = round(drawdown_pct, 2)
    checks["max_drawdown_pct"] = limits.max_drawdown_pct
    if drawdown_pct >= limits.max_drawdown_pct:
        reject(f"Maximum drawdown reached: {round(drawdown_pct, 2)}%.")

    checks["open_positions"] = open_positions
    checks["max_open_positions"] = limits.max_open_positions
    if open_positions >= limits.max_open_positions:
        reject(f"Maximum open positions reached ({limits.max_open_positions}).")

    quantity = requested_quantity
    if per_share_risk and per_share_risk > 0 and equity > 0:
        risk_budget = equity * limits.max_risk_per_trade_pct / 100
        max_by_risk = risk_budget / per_share_risk
        if quantity is None:
            # Automatic sizing: the risk budget alone can ask for more than the
            # account when the stop is tight, so fit every other limit as well.
            # Explicit quantities are never resized, only checked below.
            quantity = max_by_risk
            if direction == "BUY" and math.isfinite(price) and price > 0:
                cost_rate = (settings.paper_fee_bps + settings.paper_slippage_bps) / 10000
                room = min(
                    cash / (1 + cost_rate),
                    equity * limits.max_concentration_pct / 100 - symbol_exposure_value,
                    equity * limits.max_exposure_pct / 100 - current_exposure_value,
                    equity * limits.max_leverage - current_exposure_value,
                )
                quantity = min(quantity, math.floor(max(0.0, room) / price * 10000) / 10000)
                if quantity <= 0:
                    reject("No room for a new position within the cash, exposure and concentration limits.")
        checks["risk_budget"] = round(risk_budget, 2)
        checks["max_quantity_by_risk"] = round(max_by_risk, 6)
        if quantity > max_by_risk:
            reject(
                f"Requested quantity {round(quantity, 4)} exceeds the risk budget "
                f"({round(max_by_risk, 4)} units at {round(per_share_risk, 4)} risk per unit)."
            )

    if quantity is None:
        quantity = 0.0
    notional = quantity * price
    checks["notional"] = round(notional, 2)
    cost_rate = (settings.paper_fee_bps + settings.paper_slippage_bps) / 10000
    if direction == "BUY" and notional * (1 + cost_rate) > cash + 0.01:
        reject(f"Notional {round(notional, 2)} plus costs exceeds available cash {round(cash, 2)}.")

    projected_exposure = current_exposure_value + (notional if direction == "BUY" else 0)
    exposure_pct = projected_exposure / equity * 100 if equity > 0 else 0
    checks["projected_exposure_pct"] = round(exposure_pct, 2)
    checks["max_exposure_pct"] = limits.max_exposure_pct
    if exposure_pct > limits.max_exposure_pct:
        reject(
            f"Projected exposure {round(exposure_pct, 2)}% exceeds the "
            f"{limits.max_exposure_pct}% limit."
        )

    projected_symbol = symbol_exposure_value + (notional if direction == "BUY" else 0)
    concentration_pct = projected_symbol / equity * 100 if equity > 0 else 0
    checks["concentration_pct"] = round(concentration_pct, 2)
    checks["max_concentration_pct"] = limits.max_concentration_pct
    if concentration_pct > limits.max_concentration_pct:
        reject(
            f"Position concentration {round(concentration_pct, 2)}% exceeds the "
            f"{limits.max_concentration_pct}% limit."
        )

    leverage = projected_exposure / equity if equity > 0 else 0
    checks["leverage"] = round(leverage, 3)
    checks["max_leverage"] = limits.max_leverage
    if leverage > limits.max_leverage:
        reject(f"Projected leverage {round(leverage, 3)} exceeds {limits.max_leverage}.")

    risk_amount = quantity * per_share_risk if per_share_risk else 0.0
    risk_pct = risk_amount / equity * 100 if equity > 0 else 0
    checks["risk_amount"] = round(risk_amount, 2)
    checks["risk_pct"] = round(risk_pct, 3)
    checks["max_risk_per_trade_pct"] = limits.max_risk_per_trade_pct
    if risk_pct > limits.max_risk_per_trade_pct + 1e-9:
        reject(
            f"Trade risk {round(risk_pct, 3)}% exceeds the "
            f"{limits.max_risk_per_trade_pct}% per-trade limit."
        )

    if take_profit is not None and (
        (direction == "BUY" and take_profit <= price) or (direction == "SELL" and take_profit >= price)
    ):
        side = "above" if direction == "BUY" else "below"
        reject(f"Take-profit must be {side} the entry price.")

    risk_reward = None
    if take_profit is not None and stop_loss is not None and per_share_risk:
        reward = abs(take_profit - price)
        risk_reward = round(reward / per_share_risk, 2) if per_share_risk > 0 else None
        checks["risk_reward"] = risk_reward
        if risk_reward is not None and risk_reward < 1.0:
            reject(f"Risk/reward {risk_reward} is below the minimum of 1.0.")

    if approved:
        reasons.append("All deterministic risk checks passed.")
    return RiskDecision(
        approved=approved,
        reasons=reasons,
        checks=checks,
        suggested_quantity=max(0.0, math.floor((quantity or 0) * 10000) / 10000),
        risk_amount=risk_amount,
        risk_pct=risk_pct,
        risk_reward=risk_reward,
    )
