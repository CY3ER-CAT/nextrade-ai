from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.core_routes import default_portfolio
from app.api.serializers import instrument_dict, news_dict, quote_dict
from app.database.session import get_db
from app.indicators.engine import analyze_dataframe, fibonacci_levels, support_resistance
from app.market_data.service import market_data
from app.market_data.yahoo import SUPPORTED_TIMEFRAMES
from app.models.entities import Instrument, NewsItem, Portfolio, SentimentSnapshot, User, Watchlist
from app.patterns.engine import detect_all
from app.services.news import refresh_news, sentiment_summary, store_sentiment_snapshot
from app.schemas.api import WatchlistRequest

router = APIRouter(tags=["markets"])


async def _instrument(session: AsyncSession, symbol: str) -> Instrument:
    instrument = await session.scalar(
        select(Instrument).where(Instrument.symbol == symbol.upper())
    )
    if instrument is None:
        raise HTTPException(status_code=404, detail=f"Instrument {symbol} not found")
    return instrument


@router.get("/markets")
async def markets(
    asset_class: str | None = None,
    search: str | None = None,
    sort: str = "symbol",
    limit: int = 100,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    query = select(Instrument).where(Instrument.is_active.is_(True))
    if asset_class:
        query = query.where(Instrument.asset_class == asset_class.upper())
    if search:
        term = f"%{search.upper()}%"
        query = query.where(or_(Instrument.symbol.ilike(term), Instrument.name.ilike(term)))
    instruments = list(await session.scalars(query.limit(min(max(limit, 1), 200))))
    quotes = await market_data.quotes(instruments)
    rows = [quote_dict(instrument, quotes.get(instrument.symbol)) for instrument in instruments]
    if sort == "change_pct":
        rows.sort(key=lambda row: (row.get("change_pct") is None, row.get("change_pct") or 0), reverse=True)
    elif sort == "price":
        rows.sort(key=lambda row: (row.get("price") is None, row.get("price") or 0), reverse=True)
    elif sort == "volume":
        rows.sort(key=lambda row: (row.get("volume") is None, row.get("volume") or 0), reverse=True)
    else:
        rows.sort(key=lambda row: row["symbol"])
    return {
        "rows": rows,
        "count": len(rows),
        "asset_classes": sorted({row["asset_class"] for row in rows}),
        "supported_timeframes": SUPPORTED_TIMEFRAMES,
        "provider": await market_data.market_status(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/instruments")
async def instruments(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    rows = list(await session.scalars(select(Instrument).order_by(Instrument.symbol)))
    return {"instruments": [instrument_dict(instrument) for instrument in rows]}


@router.get("/instruments/{symbol}")
async def instrument_detail(symbol: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    instrument = await _instrument(session, symbol)
    quote = await market_data.quote(instrument)
    return {"instrument": instrument_dict(instrument), "quote": quote.as_dict()}


@router.get("/instruments/{symbol}/quote")
async def instrument_quote(symbol: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    instrument = await _instrument(session, symbol)
    quote = await market_data.quote(instrument)
    return quote_dict(instrument, quote)


@router.get("/charts/{symbol}")
async def chart(
    symbol: str,
    timeframe: str = "1d",
    limit: int = 300,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    instrument = await _instrument(session, symbol)
    if timeframe not in SUPPORTED_TIMEFRAMES:
        raise HTTPException(status_code=400, detail=f"Unsupported timeframe: {timeframe}")
    frame = await market_data.candles(instrument, timeframe=timeframe, limit=min(max(limit, 20), 800))
    df = frame.dataframe
    candles = []
    for _, row in df.iterrows():
        timestamp = row["timestamp"]
        candles.append(
            {
                "time": int(timestamp.timestamp()),
                "date": timestamp.isoformat(),
                "open": round(float(row["open"]), 4),
                "high": round(float(row["high"]), 4),
                "low": round(float(row["low"]), 4),
                "close": round(float(row["close"]), 4),
                "volume": round(float(row["volume"]), 2),
            }
        )
    return {
        "symbol": instrument.symbol,
        "name": instrument.name,
        "timeframe": timeframe,
        "candles": candles,
        "count": len(candles),
        "source": frame.source,
        "is_demo": frame.is_demo,
        "meta": frame.meta,
        "supported_timeframes": SUPPORTED_TIMEFRAMES,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "note": "DEMO DATA is synthetic and clearly labelled." if frame.is_demo else "Public delayed market data.",
    }


@router.get("/indicators/{symbol}")
async def indicators(
    symbol: str,
    timeframe: str = "1d",
    limit: int = 300,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    instrument = await _instrument(session, symbol)
    if timeframe not in SUPPORTED_TIMEFRAMES:
        raise HTTPException(status_code=400, detail=f"Unsupported timeframe: {timeframe}")
    frame = await market_data.candles(instrument, timeframe=timeframe, limit=min(max(limit, 30), 800))
    analysis = analyze_dataframe(frame.dataframe)
    return {
        "symbol": instrument.symbol,
        "timeframe": timeframe,
        "source": frame.source,
        "is_demo": frame.is_demo,
        **analysis,
    }


@router.get("/patterns/{symbol}")
async def patterns(
    symbol: str,
    timeframe: str = "1d",
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    instrument = await _instrument(session, symbol)
    frame = await market_data.candles(instrument, timeframe=timeframe, limit=400)
    detected = detect_all(frame.dataframe)
    return {
        "symbol": instrument.symbol,
        "timeframe": timeframe,
        "source": frame.source,
        "is_demo": frame.is_demo,
        "support_resistance": support_resistance(frame.dataframe),
        "fibonacci": fibonacci_levels(frame.dataframe),
        **detected,
    }


@router.get("/watchlists")
async def get_watchlist(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    watchlists = list(
        await session.scalars(select(Watchlist).where(Watchlist.user_id == portfolio.user_id))
    )
    instruments = list(
        await session.scalars(
            select(Instrument).where(Instrument.id.in_([item.instrument_id for item in watchlists] or [0]))
        )
    )
    quotes = await market_data.quotes(instruments)
    return {
        "rows": [quote_dict(instrument, quotes.get(instrument.symbol)) for instrument in instruments],
        "count": len(instruments),
    }


@router.post("/watchlists")
async def add_watchlist(payload: WatchlistRequest, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    instrument = await _instrument(session, payload.symbol)
    existing = await session.scalar(
        select(Watchlist).where(
            Watchlist.user_id == portfolio.user_id,
            Watchlist.instrument_id == instrument.id,
        )
    )
    if existing is None:
        session.add(Watchlist(user_id=portfolio.user_id, instrument_id=instrument.id))
        await session.commit()
    return {"ok": True, "symbol": instrument.symbol}


@router.delete("/watchlists/{symbol}")
async def remove_watchlist(symbol: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    portfolio = await default_portfolio(session)
    instrument = await _instrument(session, symbol)
    existing = await session.scalar(
        select(Watchlist).where(
            Watchlist.user_id == portfolio.user_id,
            Watchlist.instrument_id == instrument.id,
        )
    )
    if existing:
        await session.delete(existing)
        await session.commit()
    return {"ok": True, "symbol": instrument.symbol}


@router.get("/news")
async def news(
    symbol: str | None = None,
    limit: int = 50,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    query = select(NewsItem).order_by(desc(NewsItem.published_at)).limit(min(max(limit, 1), 200))
    if symbol:
        instrument = await _instrument(session, symbol)
        query = (
            select(NewsItem)
            .where(NewsItem.instrument_id == instrument.id)
            .order_by(desc(NewsItem.published_at))
            .limit(min(max(limit, 1), 200))
        )
    items = list(await session.scalars(query))
    instruments = list(
        await session.scalars(
            select(Instrument).where(
                Instrument.id.in_([item.instrument_id for item in items if item.instrument_id] or [0])
            )
        )
    )
    by_id = {item.id: item for item in instruments}
    return {
        "items": [news_dict(item, by_id.get(item.instrument_id)) for item in items],
        "count": len(items),
        "note": "Headlines and publication times are preserved from the provider. No headlines are generated.",
    }


@router.post("/news/refresh")
async def news_refresh(
    symbols: str | None = None,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if symbols:
        selected = [await _instrument(session, symbol.strip()) for symbol in symbols.split(",") if symbol.strip()]
    else:
        portfolio = await default_portfolio(session)
        watchlists = list(
            await session.scalars(select(Watchlist).where(Watchlist.user_id == portfolio.user_id))
        )
        selected = list(
            await session.scalars(
                select(Instrument).where(Instrument.id.in_([item.instrument_id for item in watchlists] or [0]))
            )
        )
    if not selected:
        selected = list(await session.scalars(select(Instrument).limit(8)))
    result = await refresh_news(session, selected, market_data.provider, per_symbol=6)
    return {**result, "symbols": [instrument.symbol for instrument in selected]}


@router.get("/sentiment")
async def sentiment(
    symbol: str | None = None,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    instrument = await _instrument(session, symbol) if symbol else None
    summary = await sentiment_summary(session, instrument.id if instrument else None)
    history = list(
        await session.scalars(
            select(SentimentSnapshot)
            .where(SentimentSnapshot.instrument_id == (instrument.id if instrument else None))
            .order_by(SentimentSnapshot.created_at.desc())
            .limit(30)
        )
    )
    return {
        "symbol": instrument.symbol if instrument else None,
        **summary,
        "history": [
            {
                "time": snapshot.created_at.isoformat(),
                "score": snapshot.score,
                "positive": snapshot.positive,
                "negative": snapshot.negative,
                "neutral": snapshot.neutral,
            }
            for snapshot in reversed(history)
        ],
        "note": "Sentiment is calculated only from stored headlines with identified sources.",
    }


@router.post("/sentiment/refresh")
async def sentiment_refresh(
    symbol: str | None = None, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    instrument = await _instrument(session, symbol) if symbol else None
    summary = await sentiment_summary(session, instrument.id if instrument else None)
    await store_sentiment_snapshot(session, instrument.id if instrument else None, summary)
    return {"symbol": instrument.symbol if instrument else None, **summary}
