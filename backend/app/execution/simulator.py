from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.models.entities import (
    AuditRecord,
    Execution,
    Instrument,
    Order,
    Portfolio,
    PortfolioSnapshot,
    Position,
    Setting,
    Trade,
)
from app.risk.engine import RiskDecision, RiskLimits, evaluate_trade

logger = get_logger(__name__)


async def _open_positions(session: AsyncSession, portfolio_id: int) -> list[Position]:
    result = await session.scalars(
        select(Position).where(
            Position.portfolio_id == portfolio_id, Position.status == "OPEN"
        )
        # Another session may have traded since this one loaded the rows.
        .execution_options(populate_existing=True)
    )
    return list(result)


async def current_risk_limits(session: AsyncSession) -> RiskLimits:
    """The limits saved from the Risk page, on top of the configured defaults."""
    row = await session.scalar(select(Setting).where(Setting.key == "risk"))
    return RiskLimits.from_settings(row.value if row and isinstance(row.value, dict) else None)


async def peak_equity(session: AsyncSession, portfolio: Portfolio) -> float:
    """Highest known equity, including snapshots taken before it was tracked."""
    snapshots = await session.scalar(
        select(func.max(PortfolioSnapshot.equity)).where(PortfolioSnapshot.portfolio_id == portfolio.id)
    )
    return max(portfolio.peak_equity or 0.0, snapshots or 0.0, portfolio.initial_balance, portfolio.equity)


def _roll_day(portfolio: Portfolio) -> None:
    """On the first use in a new UTC day, start measuring day P&L from here."""
    today = datetime.now(timezone.utc).date().isoformat()
    if portfolio.day_start_date != today or portfolio.day_start_equity is None:
        portfolio.day_start_date = today
        portfolio.day_start_equity = portfolio.equity
        portfolio.day_pnl = 0.0


async def portfolio_exposure(session: AsyncSession, portfolio_id: int) -> tuple[float, dict[int, float]]:
    positions = await _open_positions(session, portfolio_id)
    total = sum(position.market_value for position in positions)
    by_instrument = {position.instrument_id: position.market_value for position in positions}
    return total, by_instrument


async def pre_trade_check(
    session: AsyncSession,
    portfolio: Portfolio,
    instrument: Instrument,
    *,
    direction: str,
    quantity: float | None,
    price: float,
    stop_loss: float | None,
    take_profit: float | None,
    peak: float | None = None,
    limits: dict[str, Any] | None = None,
) -> RiskDecision:
    _roll_day(portfolio)
    positions = await _open_positions(session, portfolio.id)
    exposure, by_instrument = await portfolio_exposure(session, portfolio.id)
    return evaluate_trade(
        direction=direction,
        price=price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        equity=portfolio.equity,
        cash=portfolio.cash,
        open_positions=len(positions),
        current_exposure_value=exposure,
        symbol_exposure_value=by_instrument.get(instrument.id, 0.0),
        daily_pnl=portfolio.day_pnl,
        peak_equity=peak or await peak_equity(session, portfolio),
        requested_quantity=quantity,
        halted=portfolio.halted,
        limits=await current_risk_limits(session) if limits is None else RiskLimits.from_settings(limits),
    )


def _fill_price(side: str, price: float, order_type: str, limit_price: float | None, slippage_bps: float) -> float | None:
    slip = price * slippage_bps / 10000
    if order_type == "MARKET":
        return price + slip if side == "BUY" else price - slip
    if limit_price is None:
        return None
    if side == "BUY" and limit_price >= price:
        return min(price + slip, limit_price)
    if side == "SELL" and limit_price <= price:
        return max(price - slip, limit_price)
    return None


async def submit_order(
    session: AsyncSession,
    *,
    portfolio: Portfolio,
    instrument: Instrument,
    side: str,
    quantity: float,
    order_type: str = "MARKET",
    limit_price: float | None = None,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    market_price: float,
    risk_decision: RiskDecision | None = None,
    reason: str = "",
    is_demo: bool = False,
    timeframe: str | None = None,
) -> Order:
    side = side.upper()
    order_type = order_type.upper()
    if side not in {"BUY", "SELL"}:
        raise ValueError("Side must be BUY or SELL")
    if order_type not in {"MARKET", "LIMIT"}:
        raise ValueError("Order type must be MARKET or LIMIT")
    if not math.isfinite(quantity) or quantity <= 0:
        raise ValueError("Quantity must be positive")
    if not math.isfinite(market_price) or market_price <= 0:
        raise ValueError("Market price must be positive")
    if order_type == "LIMIT" and limit_price is None:
        raise ValueError("A LIMIT order needs a limit price")

    order = Order(
        portfolio_id=portfolio.id,
        instrument_id=instrument.id,
        side=side,
        order_type=order_type,
        quantity=quantity,
        limit_price=limit_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        status="PENDING",
        reason=reason,
        is_simulated=True,
        timeframe=timeframe,
    )
    session.add(order)
    # The insert takes the SQLite write lock, so the balances re-read here
    # cannot be changed by another session before this order commits.
    await session.flush()
    await session.refresh(portfolio)

    if risk_decision is not None and not risk_decision.approved:
        order.status = "REJECTED"
        order.reason = (reason + " | " + "; ".join(risk_decision.reasons)).strip(" |")
        session.add(
            AuditRecord(
                action="order.rejected",
                entity="order",
                entity_id=order.id,
                details={"reasons": risk_decision.reasons, "checks": risk_decision.checks},
            )
        )
        await session.commit()
        return order

    fill = _fill_price(side, market_price, order_type, limit_price, settings.paper_slippage_bps)
    if fill is None:
        order.status = "OPEN"
        # Keep ``reason``: it is the strategy the eventual trade is attributed to.
        await session.commit()
        return order

    await _apply_fill(
        session,
        portfolio=portfolio,
        instrument=instrument,
        order=order,
        side=side,
        quantity=quantity,
        price=fill,
        market_price=market_price,
    )
    await session.commit()
    return order


async def _apply_fill(
    session: AsyncSession,
    *,
    portfolio: Portfolio,
    instrument: Instrument,
    order: Order,
    side: str,
    quantity: float,
    price: float,
    market_price: float,
) -> None:
    _roll_day(portfolio)
    positions = await _open_positions(session, portfolio.id)
    existing = next((p for p in positions if p.instrument_id == instrument.id and p.side == "LONG"), None)
    notional = quantity * price
    fees = notional * settings.paper_fee_bps / 10000
    slippage = abs(price - market_price) * quantity

    if side == "SELL":
        if existing is None or existing.quantity < quantity - 1e-9:
            order.status = "REJECTED"
            order.reason = "Short selling is disabled; SELL requires an existing long position."
            session.add(
                AuditRecord(
                    action="order.rejected",
                    entity="order",
                    entity_id=order.id,
                    details={"reason": "no long position to close"},
                )
            )
            return
        entry = existing.avg_entry
        # Fees are a fixed rate on notional, so the buy fees paid for the units
        # being sold are exactly entry * quantity * rate. Both sides count:
        # realized P&L is net of the buy and the sell fee.
        entry_fees = entry * quantity * settings.paper_fee_bps / 10000
        realized = (price - entry) * quantity - fees - entry_fees
        existing.quantity = round(existing.quantity - quantity, 6)
        portfolio.cash = round(portfolio.cash + notional - fees, 2)
        portfolio.realized_pnl = round(portfolio.realized_pnl + realized, 2)
        if existing.quantity <= 1e-9:
            existing.status = "CLOSED"
            existing.quantity = 0
            existing.market_value = 0
            existing.unrealized_pnl = 0
        else:
            existing.market_value = round(existing.quantity * market_price, 2)
            existing.unrealized_pnl = round((market_price - entry) * existing.quantity, 2)
        await _record_trade(
            session,
            portfolio=portfolio,
            instrument=instrument,
            position=existing,
            order=order,
            quantity=quantity,
            entry=entry,
            price=price,
            pnl=realized,
            fees=fees + entry_fees,
        )
    else:
        portfolio.cash = round(portfolio.cash - notional - fees, 2)
        if existing is None:
            existing = Position(
                portfolio_id=portfolio.id,
                instrument_id=instrument.id,
                side="LONG",
                quantity=quantity,
                avg_entry=price,
                current_price=market_price,
                market_value=round(quantity * market_price, 2),
                unrealized_pnl=round((market_price - price) * quantity, 2),
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
                status="OPEN",
            )
            session.add(existing)
        else:
            total_qty = existing.quantity + quantity
            existing.avg_entry = round(
                (existing.avg_entry * existing.quantity + price * quantity) / total_qty, 6
            )
            existing.quantity = round(total_qty, 6)
            existing.current_price = market_price
            existing.market_value = round(total_qty * market_price, 2)
            existing.unrealized_pnl = round((market_price - existing.avg_entry) * total_qty, 2)
            if order.stop_loss is not None:
                existing.stop_loss = order.stop_loss
            if order.take_profit is not None:
                existing.take_profit = order.take_profit

    order.status = "FILLED"
    order.fill_price = round(price, 6)
    order.fees = round(fees, 4)
    order.slippage = round(slippage, 4)
    order.filled_at = datetime.now(timezone.utc)
    session.add(
        Execution(
            order_id=order.id,
            price=price,
            quantity=quantity,
            fees=fees,
            slippage=slippage,
        )
    )
    session.add(
        AuditRecord(
            action="order.filled",
            entity="order",
            entity_id=order.id,
            details={
                "symbol": instrument.symbol,
                "side": side,
                "quantity": quantity,
                "price": round(price, 6),
                "fees": round(fees, 4),
                "slippage": round(slippage, 4),
                "simulated": True,
            },
        )
    )
    await _refresh_portfolio(session, portfolio)


async def _record_trade(
    session: AsyncSession,
    *,
    portfolio: Portfolio,
    instrument: Instrument,
    position: Position,
    order: Order,
    quantity: float,
    entry: float,
    price: float,
    pnl: float,
    fees: float,
) -> None:
    """Record one sell. Partial sells count too, or their P&L would vanish from the statistics."""
    # Attribute the trade to the entry strategy, not to the closing order's
    # generic "position close" reason.
    entry_order = await session.scalar(
        select(Order)
        .where(
            Order.portfolio_id == portfolio.id,
            Order.instrument_id == instrument.id,
            Order.side == "BUY",
            Order.status == "FILLED",
        )
        .order_by(Order.filled_at.desc())
        .limit(1)
    )
    strategy_slug = (entry_order.reason if entry_order else "") or order.reason or "manual"
    timeframe = entry_order.timeframe if entry_order else None
    trade = Trade(
        portfolio_id=portfolio.id,
        instrument_id=instrument.id,
        side="LONG",
        quantity=quantity,
        entry_price=entry,
        exit_price=price,
        pnl=pnl,
        fees=fees,
        opened_at=position.opened_at,
        closed_at=datetime.now(timezone.utc),
        strategy=strategy_slug,
        timeframe=timeframe,
        # Why it was sold (e.g. "autopilot exit: stop-loss hit").
        notes=order.reason or "Simulated paper trade",
        is_simulated=True,
    )
    session.add(trade)
    await session.flush()
    # Close the learning loop on the normal simulator path. A failure here
    # must never roll back or block a completed fill.
    try:
        from app.services.judge_service import MasterTradeJudge

        await MasterTradeJudge(session).record_trade_loss_analysis(
            trade_id=trade.id,
            direction="LONG",
            entry_price=entry,
            exit_price=price,
            pnl=pnl,
            strategy_slug=strategy_slug,
            # Learning buckets need a timeframe; manual trades use the default.
            timeframe=timeframe or "1d",
        )
    except Exception:
        logger.exception("Post-trade Judge learning update failed for trade %s", trade.id)


async def _refresh_portfolio(session: AsyncSession, portfolio: Portfolio) -> None:
    _roll_day(portfolio)
    positions = await _open_positions(session, portfolio.id)
    invested = sum(position.market_value for position in positions)
    unrealized = sum(position.unrealized_pnl for position in positions)
    portfolio.equity = round(portfolio.cash + invested, 2)
    portfolio.unrealized_pnl = round(unrealized, 2)
    portfolio.day_pnl = round(portfolio.equity - (portfolio.day_start_equity or portfolio.equity), 2)
    portfolio.peak_equity = max(portfolio.peak_equity or 0.0, portfolio.initial_balance, portfolio.equity)


async def mark_to_market(
    session: AsyncSession, portfolio: Portfolio, prices: dict[int, float]
) -> None:
    await session.flush()  # a refresh discards unsaved changes
    await session.refresh(portfolio)
    positions = await _open_positions(session, portfolio.id)
    for position in positions:
        price = prices.get(position.instrument_id)
        if price is None or not math.isfinite(price) or price <= 0:
            continue
        position.current_price = round(price, 6)
        position.market_value = round(position.quantity * price, 2)
        position.unrealized_pnl = round((price - position.avg_entry) * position.quantity, 2)
    await _refresh_portfolio(session, portfolio)
    await session.commit()


async def close_position(
    session: AsyncSession, portfolio: Portfolio, position: Position, market_price: float
) -> Order:
    instrument = await session.get(Instrument, position.instrument_id)
    return await submit_order(
        session,
        portfolio=portfolio,
        instrument=instrument,
        side="SELL",
        quantity=position.quantity,
        order_type="MARKET",
        market_price=market_price,
        reason="manual close",
    )


async def match_open_orders(
    session: AsyncSession, portfolio: Portfolio, prices: dict[int, float]
) -> list[Order]:
    """Fill resting limit orders whose price has arrived; return the filled ones.

    A BUY is risk-checked again at the current price: the account may have
    changed since it was placed. While trading is halted nothing fills.
    """
    await session.flush()
    await session.refresh(portfolio)
    if portfolio.halted:
        return []
    resting = list(
        await session.scalars(
            select(Order)
            .where(Order.portfolio_id == portfolio.id, Order.status == "OPEN")
            .order_by(Order.submitted_at, Order.id)
        )
    )
    filled: list[Order] = []
    for order in resting:
        price = prices.get(order.instrument_id)
        if price is None or not math.isfinite(price) or price <= 0:
            continue
        fill = _fill_price(order.side, price, order.order_type, order.limit_price, settings.paper_slippage_bps)
        if fill is None:
            continue
        if not await _claim(session, order, "PENDING"):
            continue  # cancelled or filled elsewhere in the meantime
        await session.refresh(portfolio)
        instrument = await session.get(Instrument, order.instrument_id)
        if order.side == "BUY":
            decision = await pre_trade_check(
                session,
                portfolio,
                instrument,
                direction="BUY",
                quantity=order.quantity,
                price=price,
                stop_loss=order.stop_loss,
                take_profit=order.take_profit,
            )
            if not decision.approved:
                order.status = "REJECTED"
                order.reason = (order.reason + " | " + "; ".join(decision.reasons)).strip(" |")
                session.add(
                    AuditRecord(
                        action="order.rejected",
                        entity="order",
                        entity_id=order.id,
                        details={"reasons": decision.reasons, "checks": decision.checks},
                    )
                )
                continue
        await _apply_fill(
            session,
            portfolio=portfolio,
            instrument=instrument,
            order=order,
            side=order.side,
            quantity=order.quantity,
            price=fill,
            market_price=price,
        )
        if order.status == "FILLED":
            filled.append(order)
    await session.commit()
    return filled


async def _claim(session: AsyncSession, order: Order, status: str) -> bool:
    """Move a resting order out of OPEN exactly once, whoever gets there first."""
    result = await session.execute(
        update(Order)
        .where(Order.id == order.id, Order.status == "OPEN")
        .values(status=status)
        .execution_options(synchronize_session=False)
    )
    await session.refresh(order)
    return result.rowcount == 1


async def cancel_order(session: AsyncSession, order: Order) -> Order:
    if not await _claim(session, order, "CANCELLED"):
        raise ValueError(f"Order is {order.status}; only a resting order can be cancelled.")
    session.add(AuditRecord(action="order.cancelled", entity="order", entity_id=order.id, details={}))
    await session.commit()
    return order
