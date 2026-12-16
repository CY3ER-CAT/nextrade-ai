from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.metrics import max_drawdown, summarize_trades, trade_statistics
from app.api.core_routes import default_portfolio
from app.api.serializers import live_price, order_dict, position_dict, trade_dict
from app.backtesting.engine import BacktestConfig, run_backtest
from app.core.config import settings
from app.core.logging import get_logger
from app.database.session import get_db
from app.execution.simulator import (
    cancel_order,
    current_risk_limits,
    mark_to_market,
    match_open_orders,
    peak_equity,
    pre_trade_check,
    submit_order,
)
from app.market_data.service import market_data
from app.models.entities import (
    AuditRecord,
    BacktestRun,
    BacktestTrade,
    Instrument,
    Order,
    Portfolio,
    PortfolioSnapshot,
    Position,
    RiskEvaluation,
    Setting,
    Strategy,
    StrategyVersion,
    Trade,
)
from app.portfolio.engine import diversification, portfolio_snapshot, value_position
from app.risk.engine import RiskLimits
from app.schemas.api import BacktestRequest, ClosePositionRequest, HaltRequest, OrderRequest, RiskLimitUpdate
from app.services.events import events

router = APIRouter(tags=["trading"])
logger = get_logger(__name__)


async def _instrument_map(session: AsyncSession) -> dict[int, Instrument]:
    return {instrument.id: instrument for instrument in await session.scalars(select(Instrument))}


async def _portfolio_rows(session: AsyncSession, portfolio: Portfolio) -> tuple[list[Position], list[dict[str, Any]], dict[str, Any]]:
    positions = list(
        await session.scalars(
            select(Position).where(Position.portfolio_id == portfolio.id, Position.status == "OPEN")
        )
    )
    instruments = await _instrument_map(session)
    instruments_needed = [instruments[position.instrument_id] for position in positions if position.instrument_id in instruments]
    quotes = await market_data.quotes(instruments_needed)
    rows = []
    for position in positions:
        instrument = instruments.get(position.instrument_id)
        quote = quotes.get(instrument.symbol) if instrument else None
        rows.append(position_dict(position, instrument, live_price(quote)))
    invested = sum(row["market_value"] for row in rows)
    unrealized = sum(row["unrealized_pnl"] for row in rows)
    snapshot = portfolio_snapshot(
        cash=portfolio.cash,
        initial_balance=portfolio.initial_balance,
        positions=[
            value_position(
                symbol=row["symbol"],
                name=row["name"],
                side=row["side"],
                quantity=row["quantity"],
                avg_entry=row["avg_entry"],
                current_price=row["current_price"],
                stop_loss=row["stop_loss"],
                take_profit=row["take_profit"],
                equity=portfolio.cash + invested,
            )
            for row in rows
        ],
        realized_pnl=portfolio.realized_pnl,
        day_pnl=portfolio.day_pnl,
    )
    snapshot["diversification"] = diversification(
        [
            value_position(
                symbol=row["symbol"],
                name=row["name"],
                side=row["side"],
                quantity=row["quantity"],
                avg_entry=row["avg_entry"],
                current_price=row["current_price"],
                stop_loss=row["stop_loss"],
                take_profit=row["take_profit"],
                equity=portfolio.cash + invested,
            )
            for row in rows
        ]
    )
    snapshot["halted"] = portfolio.halted
    snapshot["positions"] = rows
    return positions, rows, snapshot


async def _mark_portfolio(session: AsyncSession, portfolio: Portfolio) -> None:
    """Update holdings to live prices, then fill any limit orders they reach."""
    held = select(Position.instrument_id).where(
        Position.portfolio_id == portfolio.id, Position.status == "OPEN"
    )
    resting = select(Order.instrument_id).where(
        Order.portfolio_id == portfolio.id, Order.status == "OPEN"
    )
    instruments = list(
        await session.scalars(
            select(Instrument).where(or_(Instrument.id.in_(held), Instrument.id.in_(resting)))
        )
    )
    quotes = await market_data.quotes(instruments)
    prices = {
        instrument.id: price
        for instrument in instruments
        if (price := live_price(quotes.get(instrument.symbol))) is not None
    }
    await mark_to_market(session, portfolio, prices)
    for order in await match_open_orders(session, portfolio, prices):
        symbol = next(item.symbol for item in instruments if item.id == order.instrument_id)
        await events.publish(
            "paper",
            {
                "type": "order",
                "order_id": order.id,
                "symbol": symbol,
                "status": order.status,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )


async def _store_snapshot(session: AsyncSession, portfolio: Portfolio, snapshot: dict[str, Any]) -> None:
    latest = await session.scalar(
        select(PortfolioSnapshot)
        .where(PortfolioSnapshot.portfolio_id == portfolio.id)
        .order_by(PortfolioSnapshot.captured_at.desc())
        .limit(1)
    )
    now = datetime.now(timezone.utc)
    latest_time = latest.captured_at if latest is not None else None
    if latest_time is not None and latest_time.tzinfo is None:
        latest_time = latest_time.replace(tzinfo=timezone.utc)
    if latest is not None and latest_time is not None and (now - latest_time).total_seconds() < 60:
        latest.equity = snapshot["equity"]
        latest.cash = snapshot["cash"]
        latest.invested = snapshot["invested_value"]
        latest.unrealized_pnl = snapshot["unrealized_pnl"]
        latest.realized_pnl = snapshot["realized_pnl"]
    else:
        session.add(
            PortfolioSnapshot(
                portfolio_id=portfolio.id,
                equity=snapshot["equity"],
                cash=snapshot["cash"],
                invested=snapshot["invested_value"],
                unrealized_pnl=snapshot["unrealized_pnl"],
                realized_pnl=snapshot["realized_pnl"],
            )
        )
    await session.commit()


@router.get("/portfolio")
async def portfolio_overview(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    await _mark_portfolio(session, portfolio)
    _, rows, snapshot = await _portfolio_rows(session, portfolio)
    await _store_snapshot(session, portfolio, snapshot)
    return {
        "portfolio": snapshot,
        "positions": rows,
        "account": {
            "id": portfolio.id,
            "name": portfolio.name,
            "halted": portfolio.halted,
            "initial_balance": portfolio.initial_balance,
        },
    }


@router.get("/portfolio/history")
async def portfolio_history(session: AsyncSession = Depends(get_db), limit: int = 200) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    rows = list(
        await session.scalars(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.portfolio_id == portfolio.id)
            .order_by(PortfolioSnapshot.captured_at.desc())
            .limit(min(max(limit, 1), 1000))
        )
    )
    return {
        "history": [
            {
                "time": row.captured_at.isoformat(),
                "equity": row.equity,
                "cash": row.cash,
                "invested": row.invested,
                "unrealized_pnl": row.unrealized_pnl,
                "realized_pnl": row.realized_pnl,
            }
            for row in reversed(rows)
        ]
    }


@router.get("/positions")
async def positions(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    _, rows, _ = await _portfolio_rows(session, portfolio)
    return {"positions": rows, "count": len(rows)}


@router.post("/orders")
async def create_order(payload: OrderRequest, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    if not payload.confirm_simulation:
        raise HTTPException(status_code=400, detail="Orders are simulated. Explicit confirmation is required.")
    portfolio = await default_portfolio(session)
    instrument = await session.scalar(
        select(Instrument).where(Instrument.symbol == payload.symbol.upper())
    )
    if instrument is None:
        raise HTTPException(status_code=404, detail="Instrument not found")
    quote = await market_data.quote(instrument)
    if quote.is_demo:
        raise HTTPException(
            status_code=503,
            detail="Provider data is unavailable and only DEMO data exists. Simulated execution is blocked to avoid misleading fills.",
        )
    price = quote.price

    if payload.side == "SELL":
        positions_rows = list(
            await session.scalars(
                select(Position).where(
                    Position.portfolio_id == portfolio.id,
                    Position.instrument_id == instrument.id,
                    Position.status == "OPEN",
                )
            )
        )
        held = sum(position.quantity for position in positions_rows)
        if payload.quantity > held + 1e-9:
            raise HTTPException(
                status_code=409,
                detail=f"Short selling is disabled. You hold {held} units of {instrument.symbol}.",
            )
        order = await submit_order(
            session,
            portfolio=portfolio,
            instrument=instrument,
            side="SELL",
            quantity=payload.quantity,
            order_type=payload.order_type,
            limit_price=payload.limit_price,
            market_price=price,
            reason=payload.strategy,
        )
    else:
        # Deterministic Judge gate for new long exposure (no LLM, fail closed).
        from app.services.judge_service import MasterTradeJudge

        try:
            judge_decision = await MasterTradeJudge(session).evaluate_order(
                instrument=instrument,
                direction="BUY",
                entry_price=price,
                quantity=payload.quantity,
                stop_loss=payload.stop_loss,
                take_profit=payload.take_profit,
                strategy_slug=payload.strategy,
                agent_outputs={},
                news_sentiment=None,
                signal_id=None,
            )
        except Exception as exc:
            logger.exception("Judge gate failed for manual order")
            raise HTTPException(
                status_code=503, detail="Judge gate unavailable; order blocked."
            ) from exc
        if judge_decision.decision != "APPROVED" or not judge_decision.risk_approved:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Master Trade Judge did not approve this order.",
                    "decision": judge_decision.decision,
                    "reasons": judge_decision.risk_reasons or [judge_decision.reason],
                },
            )

        decision = await pre_trade_check(
            session,
            portfolio,
            instrument,
            direction="BUY",
            quantity=payload.quantity,
            price=price,
            stop_loss=payload.stop_loss,
            take_profit=payload.take_profit,
        )
        if not decision.approved:
            session.add(
                RiskEvaluation(
                    approved=False,
                    reasons=decision.reasons,
                    position_size=0,
                    risk_amount=0,
                    metrics=decision.checks,
                )
            )
            await session.commit()
            raise HTTPException(
                status_code=409,
                detail={"message": "Risk checks rejected the order.", "reasons": decision.reasons, "checks": decision.checks},
            )
        order = await submit_order(
            session,
            portfolio=portfolio,
            instrument=instrument,
            side="BUY",
            quantity=payload.quantity,
            order_type=payload.order_type,
            limit_price=payload.limit_price,
            stop_loss=payload.stop_loss,
            take_profit=payload.take_profit,
            market_price=price,
            risk_decision=decision,
            reason=payload.strategy,
        )
    await events.publish(
        "paper",
        {
            "type": "order",
            "order_id": order.id,
            "symbol": instrument.symbol,
            "status": order.status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    return {"order": order_dict(order, instrument), "simulated": True}


@router.get("/orders")
async def orders(
    status: str | None = None,
    limit: int = 100,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    query = select(Order).order_by(Order.submitted_at.desc()).limit(min(max(limit, 1), 300))
    if status:
        query = query.where(Order.status == status.upper())
    rows = list(await session.scalars(query))
    instruments = await _instrument_map(session)
    return {"orders": [order_dict(order, instruments.get(order.instrument_id)) for order in rows]}


@router.post("/orders/{order_id}/cancel")
async def cancel_order_endpoint(order_id: int, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    order = await session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    try:
        await cancel_order(session, order)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"order": order_dict(order, await session.get(Instrument, order.instrument_id))}


async def process_resting_orders(session: AsyncSession) -> None:
    """Background step: skip the quotes entirely when nothing is resting."""
    portfolio = await default_portfolio(session)
    resting = await session.scalar(
        select(Order.id).where(Order.portfolio_id == portfolio.id, Order.status == "OPEN").limit(1)
    )
    if resting is not None:
        await _mark_portfolio(session, portfolio)


@router.post("/positions/{position_id}/close")
async def close_position_endpoint(
    position_id: int, payload: ClosePositionRequest, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    if not payload.confirm_simulation:
        raise HTTPException(status_code=400, detail="Explicit simulated-close confirmation is required.")
    position = await session.get(Position, position_id)
    if position is None or position.status != "OPEN":
        raise HTTPException(status_code=404, detail="Open position not found")
    portfolio = await session.get(Portfolio, position.portfolio_id)
    instrument = await session.get(Instrument, position.instrument_id)
    # Allowed while halted: a halt blocks new risk, it must not trap you in a position.
    quote = await market_data.quote(instrument)
    if quote.is_demo:
        raise HTTPException(status_code=503, detail="DEMO data cannot be used for simulated fills.")
    order = await submit_order(
        session,
        portfolio=portfolio,
        instrument=instrument,
        side="SELL",
        quantity=position.quantity,
        order_type="MARKET",
        market_price=quote.price,
        reason="position close",
    )
    await events.publish(
        "paper",
        {
            "type": "position_closed",
            "position_id": position.id,
            "symbol": instrument.symbol,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    return {"order": order_dict(order, instrument), "simulated": True}


@router.get("/risk/status")
async def risk_status(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    await _mark_portfolio(session, portfolio)
    _, rows, snapshot = await _portfolio_rows(session, portfolio)
    limits = await current_risk_limits(session)
    peak = max(await peak_equity(session, portfolio), snapshot["equity"])
    drawdown = ((peak - snapshot["equity"]) / peak * 100) if peak > 0 else 0
    rejected = int(
        await session.scalar(
            select(func.count(RiskEvaluation.id)).where(RiskEvaluation.approved.is_(False))
        )
        or 0
    )
    largest = max([row["market_value"] for row in rows] + [0])
    concentration = (largest / snapshot["equity"] * 100) if snapshot["equity"] > 0 else 0
    return {
        "halted": portfolio.halted,
        "limits": {
            "max_risk_per_trade_pct": limits.max_risk_per_trade_pct,
            "max_daily_loss_pct": limits.max_daily_loss_pct,
            "max_drawdown_pct": limits.max_drawdown_pct,
            "max_open_positions": limits.max_open_positions,
            "max_exposure_pct": limits.max_exposure_pct,
            "max_concentration_pct": limits.max_concentration_pct,
            "max_leverage": limits.max_leverage,
        },
        "current": {
            "equity": snapshot["equity"],
            "cash": snapshot["cash"],
            "exposure_pct": snapshot["exposure_pct"],
            "open_positions": snapshot["open_positions"],
            "drawdown_pct": round(drawdown, 2),
            "peak_equity": round(peak, 2),
            "daily_pnl": snapshot["day_pnl"],
            "daily_loss_limit": round(snapshot["equity"] * limits.max_daily_loss_pct / 100, 2),
            "concentration_pct": round(concentration, 2),
            "rejected_trades": rejected,
            "leverage": round(snapshot["invested_value"] / snapshot["equity"], 3) if snapshot["equity"] else 0,
        },
        "stop_loss_coverage": [
            {
                "symbol": row["symbol"],
                "has_stop": row["stop_loss"] is not None,
                "stop_loss": row["stop_loss"],
            }
            for row in rows
        ],
        "enforcement": "Backend deterministic risk engine. The LLM cannot change limits or approve trades.",
    }


@router.put("/risk/limits")
async def update_risk_limits(payload: RiskLimitUpdate, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    incoming = payload.model_dump(exclude_none=True)
    if not incoming:
        raise HTTPException(status_code=400, detail="No limits supplied")
    row = await session.scalar(select(Setting).where(Setting.key == "risk"))
    values = dict(row.value) if row and isinstance(row.value, dict) else dict(settings.risk)
    values.update(incoming)
    if row is None:
        session.add(Setting(key="risk", value=values))
    else:
        row.value = values
    session.add(
        AuditRecord(
            action="risk.limits_updated",
            entity="settings",
            details=incoming,
        )
    )
    await session.commit()
    return {"ok": True, "risk": values, "note": "New limits apply to subsequent evaluations."}


@router.post("/paper-trading/halt")
async def halt_paper(payload: HaltRequest, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    portfolio.halted = payload.halted
    session.add(
        AuditRecord(
            action="paper.halt" if payload.halted else "paper.resume",
            entity="portfolio",
            entity_id=portfolio.id,
            details={"reason": payload.reason},
        )
    )
    await session.commit()
    await events.publish(
        "notifications",
        {
            "type": "paper_halt_changed",
            "halted": portfolio.halted,
            "reason": payload.reason,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    return {"halted": portfolio.halted, "reason": payload.reason}


@router.get("/analytics/performance")
async def performance(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    trades = list(
        await session.scalars(
            select(Trade).where(Trade.portfolio_id == portfolio.id).order_by(Trade.closed_at)
        )
    )
    instruments = await _instrument_map(session)
    trade_rows = [trade_dict(trade, instruments.get(trade.instrument_id)) for trade in trades]
    snapshots = list(
        await session.scalars(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.portfolio_id == portfolio.id)
            .order_by(PortfolioSnapshot.captured_at)
        )
    )
    equity_curve = [snapshot.equity for snapshot in snapshots] or [portfolio.equity]
    # Snapshots are minutes apart, so ratios annualised per snapshot would be
    # meaningless. Use each day's closing equity; keep drawdown on the full curve.
    closing = {snapshot.captured_at.date(): snapshot.equity for snapshot in snapshots}
    metrics = summarize_trades(
        [{"pnl": trade.pnl} for trade in trades],
        [portfolio.initial_balance, *closing.values()] if closing else equity_curve,
        portfolio.initial_balance,
    )
    metrics["max_drawdown_pct"], metrics["drawdown_curve"] = max_drawdown(equity_curve)
    metrics["equity_curve"] = equity_curve
    from app.analytics.scorecard import scorecard

    card = scorecard(
        [
            {
                "pnl": trade.pnl,
                "strategy": trade.strategy,
                "symbol": row["symbol"],
                "opened_at": trade.opened_at,
                "closed_at": trade.closed_at,
            }
            for trade, row in zip(trades, trade_rows)
        ],
        metrics.get("max_drawdown_pct"),
    )
    return {
        "metrics": metrics,
        "scorecard": card,
        "statistics": trade_statistics([{"pnl": trade.pnl} for trade in trades]),
        "trades": trade_rows,
        "equity_curve": [
            {"time": snapshot.captured_at.isoformat(), "equity": snapshot.equity}
            for snapshot in snapshots
        ],
        "basis": "Closed simulated trades only.",
    }


@router.get("/trades")
async def trades(limit: int = 200, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    rows = list(
        await session.scalars(
            select(Trade).order_by(Trade.closed_at.desc()).limit(min(max(limit, 1), 500))
        )
    )
    instruments = await _instrument_map(session)
    return {"trades": [trade_dict(trade, instruments.get(trade.instrument_id)) for trade in rows]}


@router.get("/portfolio/orders")
async def portfolio_orders(limit: int = 100, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await orders(limit=limit, session=session)


@router.post("/backtesting/run")
async def backtest_run(payload: BacktestRequest, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    strategy = await session.scalar(select(Strategy).where(Strategy.slug == payload.strategy_slug))
    if strategy is None:
        raise HTTPException(status_code=404, detail="Strategy not found")
    instrument = await session.scalar(
        select(Instrument).where(Instrument.symbol == payload.symbol.upper())
    )
    if instrument is None:
        raise HTTPException(status_code=404, detail="Instrument not found")
    version = await session.scalar(
        select(StrategyVersion)
        .where(StrategyVersion.strategy_id == strategy.id)
        .order_by(StrategyVersion.version.desc())
        .limit(1)
    )
    frame = await market_data.candles(instrument, timeframe=payload.timeframe, limit=800)
    # Demo candles are allowed here: the response labels the result as demo-based.
    config = BacktestConfig(
        strategy_slug=payload.strategy_slug,
        parameters=version.parameters if version else {},
        initial_capital=payload.initial_capital,
        fees_bps=payload.fees_bps,
        slippage_bps=payload.slippage_bps,
        risk_per_trade_pct=payload.risk_per_trade_pct,
        stop_atr_mult=payload.stop_atr_mult,
        risk_reward=payload.risk_reward,
        max_holding_bars=payload.max_holding_bars,
        min_confidence=payload.min_confidence,
        timeframe=payload.timeframe,
    )
    result = await asyncio.to_thread(run_backtest, frame.dataframe, config)
    run = BacktestRun(
        strategy_version_id=version.id if version else None,
        instrument_id=instrument.id,
        timeframe=payload.timeframe,
        start_date=None,
        end_date=None,
        initial_capital=payload.initial_capital,
        fees_bps=payload.fees_bps,
        slippage_bps=payload.slippage_bps,
        status="COMPLETED" if result.get("ok") else "FAILED",
        parameters={
            "strategy_slug": payload.strategy_slug,
            "stop_atr_mult": payload.stop_atr_mult,
            "risk_reward": payload.risk_reward,
            "max_holding_bars": payload.max_holding_bars,
            "min_confidence": payload.min_confidence,
            "is_demo": frame.is_demo,
            "source": frame.source,
        },
        metrics=result.get("metrics", {}),
        completed_at=datetime.now(timezone.utc),
    )
    session.add(run)
    await session.flush()
    for trade in result.get("trades", []):
        session.add(
            BacktestTrade(
                run_id=run.id,
                side="LONG",
                entry_time=datetime.fromisoformat(str(trade["entry_time"])),
                exit_time=datetime.fromisoformat(str(trade["exit_time"])),
                entry_price=trade["entry_price"],
                exit_price=trade["exit_price"],
                quantity=trade["quantity"],
                pnl=trade["pnl"],
                fees=trade["fees"],
                reason=trade["reason"],
            )
        )
    await session.commit()
    return {
        "run_id": run.id,
        "status": run.status,
        "symbol": instrument.symbol,
        "strategy": strategy.name,
        "timeframe": payload.timeframe,
        "source": frame.source,
        "is_demo": frame.is_demo,
        **result,
        "disclaimer": (
            "Backtests are long-only simulations with next-bar execution and explicit fees. "
            "Past performance does not predict future results."
        ),
    }


@router.get("/backtesting/runs")
async def backtest_runs(session: AsyncSession = Depends(get_db), limit: int = 50) -> dict[str, Any]:
    rows = list(
        await session.scalars(
            select(BacktestRun).order_by(BacktestRun.created_at.desc()).limit(min(max(limit, 1), 200))
        )
    )
    instruments = await _instrument_map(session)
    versions = {
        version.id: version for version in await session.scalars(select(StrategyVersion))
    }
    strategies = {strategy.id: strategy for strategy in await session.scalars(select(Strategy))}
    return {
        "runs": [
            {
                "id": run.id,
                "symbol": instruments[run.instrument_id].symbol if run.instrument_id in instruments else run.instrument_id,
                "strategy": (
                    strategies[versions[run.strategy_version_id].strategy_id].name
                    if run.strategy_version_id in versions and versions[run.strategy_version_id].strategy_id in strategies
                    else "custom"
                ),
                "timeframe": run.timeframe,
                "status": run.status,
                "initial_capital": run.initial_capital,
                "metrics": run.metrics,
                "parameters": run.parameters,
                "created_at": run.created_at.isoformat(),
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            }
            for run in rows
        ]
    }


@router.get("/backtesting/runs/{run_id}")
async def backtest_run_detail(run_id: int, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    run = await session.get(BacktestRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Backtest run not found")
    trades_rows = list(
        await session.scalars(select(BacktestTrade).where(BacktestTrade.run_id == run.id).order_by(BacktestTrade.entry_time))
    )
    return {
        "run": {
            "id": run.id,
            "status": run.status,
            "timeframe": run.timeframe,
            "initial_capital": run.initial_capital,
            "fees_bps": run.fees_bps,
            "slippage_bps": run.slippage_bps,
            "parameters": run.parameters,
            "metrics": run.metrics,
            "created_at": run.created_at.isoformat(),
        },
        "trades": [
            {
                "id": trade.id,
                "entry_time": trade.entry_time.isoformat(),
                "exit_time": trade.exit_time.isoformat(),
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "quantity": trade.quantity,
                "pnl": trade.pnl,
                "fees": trade.fees,
                "reason": trade.reason,
            }
            for trade in trades_rows
        ],
    }
