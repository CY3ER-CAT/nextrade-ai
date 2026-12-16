from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.market_data.yahoo import Quote
from app.models.entities import (
    AgentDefinition,
    Instrument,
    NewsItem,
    Order,
    Position,
    Signal,
    Trade,
)


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def live_price(quote: Quote | None) -> float | None:
    """The quote's price, or None when it must not value real holdings.

    DEMO prices are synthetic: marking a position to one invents profit or
    loss, and the bogus equity then trips the drawdown limit.
    """
    return None if quote is None or quote.is_demo else quote.price


def instrument_dict(instrument: Instrument) -> dict[str, Any]:
    return {
        "id": instrument.id,
        "symbol": instrument.symbol,
        "name": instrument.name,
        "asset_class": instrument.asset_class,
        "exchange": instrument.exchange,
        "currency": instrument.currency,
        "sector": instrument.sector,
        "provider": instrument.provider,
        "provider_symbol": instrument.provider_symbol,
        "is_active": instrument.is_active,
    }


def quote_dict(instrument: Instrument, quote: Quote | None) -> dict[str, Any]:
    row = instrument_dict(instrument)
    if quote is None:
        row.update(
            {
                "price": None,
                "change": None,
                "change_pct": None,
                "volume": None,
                "market_state": "UNAVAILABLE",
                "source": "unavailable",
                "is_demo": False,
                "freshness_seconds": None,
            }
        )
        return row
    payload = quote.as_dict()
    payload.update(
        {
            "id": instrument.id,
            "asset_class": instrument.asset_class,
            "sector": instrument.sector,
            "provider": instrument.provider,
        }
    )
    return payload


def position_dict(position: Position, instrument: Instrument | None, price: float | None = None) -> dict[str, Any]:
    current = price if price is not None else position.current_price
    market_value = position.quantity * current
    pnl = (current - position.avg_entry) * position.quantity
    basis = position.avg_entry * position.quantity
    return {
        "id": position.id,
        "symbol": instrument.symbol if instrument else str(position.instrument_id),
        "name": instrument.name if instrument else "",
        "asset_class": instrument.asset_class if instrument else "",
        "side": position.side,
        "quantity": round(position.quantity, 6),
        "avg_entry": round(position.avg_entry, 4),
        "current_price": round(current, 4),
        "market_value": round(market_value, 2),
        "unrealized_pnl": round(pnl, 2),
        "unrealized_pct": round((pnl / basis * 100) if basis else 0.0, 2),
        "stop_loss": position.stop_loss,
        "take_profit": position.take_profit,
        "status": position.status,
        "opened_at": iso(position.opened_at),
    }


def signal_dict(signal: Signal, instrument: Instrument | None, strategy_name: str | None = None) -> dict[str, Any]:
    return {
        "id": signal.id,
        "symbol": instrument.symbol if instrument else str(signal.instrument_id),
        "name": instrument.name if instrument else "",
        "strategy": strategy_name or "strategy",
        "strategy_version_id": signal.strategy_version_id,
        "direction": signal.direction,
        "timeframe": signal.timeframe,
        "entry_price": signal.entry_price,
        "stop_loss": signal.stop_loss,
        "take_profit": signal.take_profit,
        "risk_reward": signal.risk_reward,
        "confidence": signal.confidence,
        "rationale": signal.rationale,
        "indicators": signal.indicators,
        "patterns": signal.patterns,
        "news_context": signal.news_context,
        "status": signal.status,
        "data_timestamp": iso(signal.data_timestamp),
        "created_at": iso(signal.created_at),
        "is_demo": signal.is_demo,
    }


def order_dict(order: Order, instrument: Instrument | None) -> dict[str, Any]:
    return {
        "id": order.id,
        "symbol": instrument.symbol if instrument else str(order.instrument_id),
        "name": instrument.name if instrument else "",
        "side": order.side,
        "order_type": order.order_type,
        "quantity": order.quantity,
        "limit_price": order.limit_price,
        "stop_loss": order.stop_loss,
        "take_profit": order.take_profit,
        "status": order.status,
        "fill_price": order.fill_price,
        "fees": order.fees,
        "slippage": order.slippage,
        "reason": order.reason,
        "is_simulated": order.is_simulated,
        "submitted_at": iso(order.submitted_at),
        "filled_at": iso(order.filled_at),
    }


def trade_dict(trade: Trade, instrument: Instrument | None) -> dict[str, Any]:
    return {
        "id": trade.id,
        "symbol": instrument.symbol if instrument else str(trade.instrument_id),
        "side": trade.side,
        "quantity": trade.quantity,
        "entry_price": trade.entry_price,
        "exit_price": trade.exit_price,
        "pnl": round(trade.pnl, 2),
        "fees": round(trade.fees, 2),
        "opened_at": iso(trade.opened_at),
        "closed_at": iso(trade.closed_at),
        "strategy": trade.strategy,
        "timeframe": trade.timeframe,
        "exit_reason": trade.notes or "",
        "is_simulated": trade.is_simulated,
    }


def news_dict(item: NewsItem, instrument: Instrument | None) -> dict[str, Any]:
    return {
        "id": item.id,
        "symbol": instrument.symbol if instrument else None,
        "headline": item.headline,
        "url": item.url,
        "source": item.source,
        "published_at": iso(item.published_at),
        "summary": item.summary,
        "relevance": item.relevance,
        "sentiment": item.sentiment,
        "sentiment_score": item.sentiment_score,
        "is_demo": item.is_demo,
    }


def agent_dict(definition: AgentDefinition, runtime_status: dict[str, Any] | None = None) -> dict[str, Any]:
    status = runtime_status or {}
    return {
        "id": definition.id,
        "name": definition.name,
        "role": definition.role,
        "description": definition.description,
        "mode": definition.mode,
        "enabled": definition.enabled,
        "sort_order": definition.sort_order,
        "status": status.get("status", "IDLE"),
        "current_task": status.get("current_task"),
        "last_activity": status.get("last_activity"),
        "last_output": status.get("last_output"),
        "errors": status.get("errors", 0),
        "runs": status.get("runs", 0),
        "avg_duration_ms": status.get("avg_duration_ms", 0),
    }


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
