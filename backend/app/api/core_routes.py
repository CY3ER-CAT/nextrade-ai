from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runtime import runtime
from app.ai.ollama import ollama_client
from app.api.serializers import (
    agent_dict,
    instrument_dict,
    iso,
    live_price,
    news_dict,
    order_dict,
    position_dict,
    quote_dict,
    signal_dict,
    trade_dict,
)
from app.core.config import LOG_DIR, settings
from app.database.session import get_db
from app.market_data.service import market_data
from app.models.entities import (
    AgentDefinition,
    AgentTask,
    InferenceLog,
    Instrument,
    NewsItem,
    Order,
    Portfolio,
    PortfolioSnapshot,
    Position,
    Signal,
    SystemAlert,
    Trade,
    User,
    Watchlist,
)
from app.services import monitoring
from app.services.settings import public_settings, update_settings, load_settings
from app.schemas.api import SettingsUpdate

router = APIRouter(tags=["core"])

INDEX_SYMBOLS = ["^GSPC", "^IXIC", "^DJI"]


async def default_portfolio(session: AsyncSession) -> Portfolio:
    portfolio = await session.scalar(select(Portfolio).order_by(Portfolio.id).limit(1))
    if portfolio is None:
        user = await session.scalar(select(User).order_by(User.id).limit(1))
        if user is None:
            user = User(email="local@nextrade.ai", display_name="Local Trader")
            session.add(user)
            await session.flush()
        portfolio = Portfolio(
            user_id=user.id,
            initial_balance=settings.paper_initial_balance,
            cash=settings.paper_initial_balance,
            equity=settings.paper_initial_balance,
        )
        session.add(portfolio)
        await session.commit()
    return portfolio


@router.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "NEXTRADE AI",
        "version": settings.version,
        "environment": settings.environment,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/dashboard")
async def dashboard(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    instruments = list(await session.scalars(select(Instrument).where(Instrument.is_active.is_(True))))
    by_id = {instrument.id: instrument for instrument in instruments}
    by_symbol = {instrument.symbol: instrument for instrument in instruments}
    watchlists = list(
        await session.scalars(select(Watchlist).where(Watchlist.user_id == portfolio.user_id))
    )
    watch_instruments = [by_id[item.instrument_id] for item in watchlists if item.instrument_id in by_id]
    index_instruments = [by_symbol[symbol] for symbol in INDEX_SYMBOLS if symbol in by_symbol]
    held_instruments = list(
        await session.scalars(
            select(Instrument)
            .join(Position, Position.instrument_id == Instrument.id)
            .where(Position.portfolio_id == portfolio.id, Position.status == "OPEN")
        )
    )
    quote_targets = {instrument.symbol: instrument for instrument in watch_instruments + instruments[:12] + index_instruments + held_instruments}
    quotes = await market_data.quotes(list(quote_targets.values()))

    positions = list(
        await session.scalars(
            select(Position).where(Position.portfolio_id == portfolio.id, Position.status == "OPEN")
        )
    )
    position_rows = [
        position_dict(position, instrument, live_price(quotes.get(instrument.symbol)) if instrument else None)
        for position in positions
        for instrument in [by_id.get(position.instrument_id)]
    ]
    invested = sum(row["market_value"] for row in position_rows)
    unrealized = sum(row["unrealized_pnl"] for row in position_rows)
    equity = portfolio.cash + invested

    watch_rows = [
        quote_dict(instrument, quotes.get(instrument.symbol)) for instrument in watch_instruments
    ]
    movers = sorted(
        [row for row in quote_dict_rows(instruments, quotes) if row.get("change_pct") is not None],
        key=lambda row: row["change_pct"],
        reverse=True,
    )
    gainers = movers[:5]
    losers = list(reversed(movers[-5:])) if len(movers) >= 5 else list(reversed(movers))

    signals = list(
        await session.scalars(select(Signal).order_by(Signal.created_at.desc()).limit(10))
    )
    signal_instruments = {
        instrument.id: instrument
        for instrument in await session.scalars(
            select(Instrument).where(Instrument.id.in_(list({signal.instrument_id for signal in signals} or [0])))
        )
    }
    trades = list(
        await session.scalars(select(Trade).order_by(Trade.closed_at.desc()).limit(10))
    )
    trade_instruments = {
        instrument.id: instrument
        for instrument in await session.scalars(
            select(Instrument).where(Instrument.id.in_(list({trade.instrument_id for trade in trades} or [0])))
        )
    }
    news_items = list(
        await session.scalars(select(NewsItem).order_by(NewsItem.published_at.desc()).limit(8))
    )
    news_instruments = {
        instrument.id: instrument
        for instrument in await session.scalars(
            select(Instrument).where(Instrument.id.in_(list({item.instrument_id for item in news_items if item.instrument_id} or [0])))
        )
    }
    counts = {
        "active": await session.scalar(select(func.count(Signal.id)).where(Signal.status == "approved")),
        "validated": await session.scalar(select(func.count(Signal.id)).where(Signal.status == "approved")),
        "rejected": await session.scalar(select(func.count(Signal.id)).where(Signal.status == "rejected")),
        "total": await session.scalar(select(func.count(Signal.id))),
    }
    agents = list(await session.scalars(select(AgentDefinition).order_by(AgentDefinition.sort_order)))
    agent_rows = [agent_dict(agent, runtime.status(agent.id)) for agent in agents]
    snapshots = list(
        await session.scalars(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.portfolio_id == portfolio.id)
            .order_by(PortfolioSnapshot.captured_at.desc())
            .limit(60)
        )
    )
    equity_curve = [
        {"time": snapshot.captured_at.isoformat(), "equity": snapshot.equity}
        for snapshot in reversed(snapshots)
    ]
    if not equity_curve:
        session.add(
            PortfolioSnapshot(
                portfolio_id=portfolio.id,
                equity=equity,
                cash=portfolio.cash,
                invested=invested,
                unrealized_pnl=unrealized,
                realized_pnl=portfolio.realized_pnl,
            )
        )
        await session.commit()
        equity_curve = [{"time": datetime.now(timezone.utc).isoformat(), "equity": equity}]

    ollama_snapshot = ollama_client.snapshot()
    return {
        "market_summary": {
            "indices": [quote_dict(instrument, quotes.get(instrument.symbol)) for instrument in index_instruments],
            "gainers": gainers,
            "losers": losers,
            "source": "Yahoo Finance",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "note": "Public delayed data. DEMO rows are labelled explicitly.",
        },
        "portfolio": {
            "id": portfolio.id,
            "cash": round(portfolio.cash, 2),
            "invested_value": round(invested, 2),
            "equity": round(equity, 2),
            "initial_balance": portfolio.initial_balance,
            "unrealized_pnl": round(unrealized, 2),
            "realized_pnl": round(portfolio.realized_pnl, 2),
            "day_pnl": round(portfolio.day_pnl, 2),
            "total_return_pct": round(((equity - portfolio.initial_balance) / portfolio.initial_balance * 100) if portfolio.initial_balance else 0, 2),
            "open_positions": len(positions),
            "halted": portfolio.halted,
            "positions": position_rows,
            "equity_curve": equity_curve,
        },
        "ai": {
            "agents_total": len(agent_rows),
            "agents_running": runtime.running_count(),
            "agent_rows": agent_rows,
            "signals": {key: int(value or 0) for key, value in counts.items()},
            "model": {
                "model": ollama_snapshot["model"],
                "queue_depth": ollama_snapshot["queue_depth"],
                "fast_requests": ollama_snapshot["fast_requests"],
                "deep_requests": ollama_snapshot["deep_requests"],
                "errors": ollama_snapshot["errors"],
                "avg_fast_ms": ollama_snapshot["avg_fast_ms"],
                "avg_deep_ms": ollama_snapshot["avg_deep_ms"],
                "last_success": ollama_snapshot["last_success"],
            },
        },
        "watchlist": watch_rows,
        "signals": [
            signal_dict(signal, signal_instruments.get(signal.instrument_id)) for signal in signals
        ],
        "trades": [trade_dict(trade, trade_instruments.get(trade.instrument_id)) for trade in trades],
        "news": [news_dict(item, news_instruments.get(item.instrument_id)) for item in news_items],
        "agents": agent_rows,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def quote_dict_rows(instruments: list[Instrument], quotes: dict) -> list[dict[str, Any]]:
    return [quote_dict(instrument, quotes.get(instrument.symbol)) for instrument in instruments]


@router.get("/model/status")
async def model_status() -> dict[str, Any]:
    return await monitoring.model_status()


@router.post("/model/warm")
async def model_warm() -> dict[str, Any]:
    warmed = await ollama_client.warm()
    health = await ollama_client.health()
    return {"warmed": warmed, "health": health, "snapshot": ollama_client.snapshot()}


@router.post("/model/test")
async def model_test() -> dict[str, Any]:
    fast = await ollama_client.chat(
        [{"role": "user", "content": "Reply with exactly: FAST OK"}],
        mode="FAST",
        num_predict=24,
        temperature=0.0,
    )
    deep = await ollama_client.chat(
        [{"role": "user", "content": "What is 17 * 23? Think briefly, then give the final answer."}],
        mode="DEEP",
        num_predict=640,
        temperature=0.0,
    )
    return {
        "fast": fast.as_dict(),
        "deep": deep.as_dict(),
        "note": "num_predict includes thinking tokens. Empty DEEP content with done_reason=length means truncation.",
    }


@router.get("/monitoring/status")
async def monitoring_status() -> dict[str, Any]:
    return await monitoring.system_status()


@router.get("/monitoring/logs")
async def monitoring_logs(lines: int = 200) -> dict[str, Any]:
    path = LOG_DIR / "nextrade.log"
    if not path.exists():
        return {"lines": []}
    content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return {"lines": content[-min(max(lines, 1), 1000):]}


@router.get("/monitoring/alerts")
async def monitoring_alerts(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    alerts = list(
        await session.scalars(select(SystemAlert).order_by(SystemAlert.created_at.desc()).limit(50))
    )
    return {
        "alerts": [
            {
                "id": alert.id,
                "severity": alert.severity,
                "source": alert.source,
                "message": alert.message,
                "details": alert.details,
                "acknowledged": alert.acknowledged,
                "created_at": alert.created_at.isoformat(),
            }
            for alert in alerts
        ]
    }


@router.get("/settings")
async def get_settings(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    values = await public_settings(session)
    values["environment"] = {
        "ollama_url": settings.ollama_url,
        "database": "SQLite" if settings.database_url.startswith("sqlite") else "PostgreSQL",
        "api_prefix": settings.api_prefix,
        "fake_live_data": False,
        "live_broker": False,
    }
    return values


@router.put("/settings")
async def put_settings(payload: SettingsUpdate, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await update_settings(session, payload.model_dump(exclude_none=True))


@router.get("/audit")
async def audit(session: AsyncSession = Depends(get_db), limit: int = 100) -> dict[str, Any]:
    from app.models.entities import AuditRecord

    records = list(
        await session.scalars(select(AuditRecord).order_by(AuditRecord.created_at.desc()).limit(min(max(limit, 1), 500)))
    )
    return {
        "records": [
            {
                "id": record.id,
                "actor": record.actor,
                "action": record.action,
                "entity": record.entity,
                "entity_id": record.entity_id,
                "details": record.details,
                "created_at": record.created_at.isoformat(),
            }
            for record in records
        ]
    }
