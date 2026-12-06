from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(slots=True)
class PositionView:
    symbol: str
    name: str
    side: str
    quantity: float
    avg_entry: float
    current_price: float
    market_value: float
    unrealized_pnl: float
    unrealized_pct: float
    stop_loss: float | None
    take_profit: float | None
    weight_pct: float


def value_position(
    *,
    symbol: str,
    name: str,
    side: str,
    quantity: float,
    avg_entry: float,
    current_price: float,
    stop_loss: float | None,
    take_profit: float | None,
    equity: float,
) -> PositionView:
    direction = 1 if side.upper() == "LONG" else -1
    market_value = quantity * current_price
    pnl = (current_price - avg_entry) * quantity * direction
    basis = avg_entry * quantity
    return PositionView(
        symbol=symbol,
        name=name,
        side=side,
        quantity=round(quantity, 6),
        avg_entry=round(avg_entry, 4),
        current_price=round(current_price, 4),
        market_value=round(market_value, 2),
        unrealized_pnl=round(pnl, 2),
        unrealized_pct=round((pnl / basis * 100) if basis else 0.0, 2),
        stop_loss=stop_loss,
        take_profit=take_profit,
        weight_pct=round((market_value / equity * 100) if equity > 0 else 0.0, 2),
    )


def portfolio_snapshot(
    *,
    cash: float,
    initial_balance: float,
    positions: list[PositionView],
    realized_pnl: float = 0.0,
    day_pnl: float = 0.0,
) -> dict[str, Any]:
    invested = sum(position.market_value for position in positions)
    unrealized = sum(position.unrealized_pnl for position in positions)
    equity = cash + invested
    total_pnl = equity - initial_balance
    exposure_pct = (invested / equity * 100) if equity > 0 else 0.0
    return {
        "cash": round(cash, 2),
        "invested_value": round(invested, 2),
        "equity": round(equity, 2),
        "initial_balance": round(initial_balance, 2),
        "realized_pnl": round(realized_pnl, 2),
        "unrealized_pnl": round(unrealized, 2),
        "day_pnl": round(day_pnl, 2),
        "total_pnl": round(total_pnl, 2),
        "total_return_pct": round((total_pnl / initial_balance * 100) if initial_balance else 0.0, 3),
        "exposure_pct": round(exposure_pct, 2),
        "open_positions": len(positions),
        "positions": [asdict(position) for position in positions],
    }


def diversification(positions: list[PositionView]) -> dict[str, Any]:
    if not positions:
        return {"largest_weight_pct": 0.0, "concentration": "none", "positions": 0}
    weights = sorted((position.weight_pct for position in positions), reverse=True)
    largest = weights[0]
    if largest >= 40:
        label = "highly concentrated"
    elif largest >= 25:
        label = "concentrated"
    elif len(positions) >= 5 and largest < 20:
        label = "diversified"
    else:
        label = "moderate"
    return {
        "largest_weight_pct": round(largest, 2),
        "top_three_weight_pct": round(sum(weights[:3]), 2),
        "concentration": label,
        "positions": len(positions),
    }
