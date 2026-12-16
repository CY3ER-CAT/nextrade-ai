from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.market_data.yahoo import YahooFinanceProvider
from app.models.entities import Instrument, NewsItem, SentimentSnapshot

logger = get_logger(__name__)

POSITIVE = {
    "beat", "beats", "surge", "surges", "rally", "rallies", "gain", "gains", "growth",
    "upgrade", "upgraded", "record", "strong", "profit", "profits", "outperform",
    "bullish", "expansion", "rising", "boost", "boosts", "wins", "optimistic",
    "improves", "improved", "positive", "recovery", "breakout", "buyback",
}
NEGATIVE = {
    "miss", "misses", "plunge", "plunges", "slump", "slumps", "fall", "falls", "loss",
    "losses", "downgrade", "downgraded", "weak", "warning", "warns", "lawsuit",
    "investigation", "bearish", "decline", "declines", "cut", "cuts", "layoffs",
    "negative", "recession", "selloff", "sell-off", "probe", "fraud", "risk",
}
NEGATORS = {"not", "no", "never", "without", "fails", "failed", "unlikely"}


def score_text(text: str) -> tuple[float, str, int, int]:
    tokens = re.findall(r"[a-z\-']+", (text or "").lower())
    positive = 0
    negative = 0
    for index, token in enumerate(tokens):
        weight = 1
        if index > 0 and tokens[index - 1] in NEGATORS:
            weight = -1
        if token in POSITIVE:
            positive += weight
        elif token in NEGATIVE:
            negative += weight
    # Absolute counts: a negated word is evidence for the other side, so
    # "growth without fraud" must not add up to nothing.
    total = abs(positive) + abs(negative)
    if total == 0:
        return 0.0, "neutral", positive, negative
    score = max(-1.0, min(1.0, (positive - negative) / total))
    if score > 0.15:
        label = "bullish"
    elif score < -0.15:
        label = "bearish"
    else:
        label = "neutral"
    return round(score, 3), label, positive, negative


def relevance(text: str, symbol: str) -> float:
    if not text:
        return 0.0
    hits = text.upper().count(symbol.upper())
    base = 0.5 if hits else 0.25
    return round(min(1.0, base + 0.1 * hits), 3)


async def fetch_news_for(
    symbols: list[str], provider: YahooFinanceProvider, count: int = 6, timeout_s: float = 6.0
) -> list[dict[str, Any]]:
    import asyncio

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for symbol in symbols:
        try:
            items = await asyncio.wait_for(provider.search_news(symbol, count=count), timeout=timeout_s)
        except Exception:
            items = []
        for item in items:
            headline = item.get("headline") or ""
            key = (item.get("url") or headline).strip()
            if not key or key in seen:
                continue
            seen.add(key)
            score, label, pos, neg = score_text(headline + " " + item.get("summary", ""))
            results.append(
                {
                    **item,
                    "symbol": symbol,
                    "sentiment_score": score,
                    "sentiment": label,
                    "positive_hits": pos,
                    "negative_hits": neg,
                    "relevance": relevance(headline + " " + item.get("summary", ""), symbol),
                }
            )
    results.sort(key=lambda item: item.get("published_at") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return results


async def refresh_news(
    session: AsyncSession, instruments: list[Instrument], provider: YahooFinanceProvider, per_symbol: int = 6
) -> dict[str, Any]:
    items = await fetch_news_for([instrument.provider_symbol for instrument in instruments], provider, per_symbol)
    by_symbol = {instrument.provider_symbol: instrument for instrument in instruments}
    stored = 0
    for item in items:
        existing = None
        if item.get("url"):
            existing = await session.scalar(select(NewsItem).where(NewsItem.url == item["url"]))
        if existing is None and item.get("headline"):
            existing = await session.scalar(
                select(NewsItem).where(
                    NewsItem.headline == item["headline"],
                    NewsItem.source == item.get("source", ""),
                )
            )
        if existing is not None:
            continue
        instrument = by_symbol.get(item.get("symbol", ""))
        session.add(
            NewsItem(
                instrument_id=instrument.id if instrument else None,
                headline=(item.get("headline") or "")[:490],
                url=item.get("url") or "",
                source=item.get("source") or "Yahoo Finance",
                published_at=item.get("published_at") or datetime.now(timezone.utc),
                summary=item.get("summary") or "",
                relevance=item.get("relevance", 0.0),
                sentiment=item.get("sentiment", "neutral"),
                sentiment_score=item.get("sentiment_score", 0.0),
                is_demo=False,
            )
        )
        stored += 1
    await session.commit()
    return {"fetched": len(items), "stored": stored, "provider": "Yahoo Finance"}


async def sentiment_summary(
    session: AsyncSession, instrument_id: int | None = None, limit: int = 100
) -> dict[str, Any]:
    query = select(NewsItem).order_by(desc(NewsItem.published_at)).limit(limit)
    if instrument_id is not None:
        query = (
            select(NewsItem)
            .where(NewsItem.instrument_id == instrument_id)
            .order_by(desc(NewsItem.published_at))
            .limit(limit)
        )
    items = list(await session.scalars(query))
    if not items:
        return {
            "label": "neutral",
            "score": 0.0,
            "positive": 0,
            "negative": 0,
            "neutral": 0,
            "sample_size": 0,
            "confidence": 0.0,
            "source": "Yahoo Finance headlines",
            "conflicting": False,
            "items": [],
        }
    positive = sum(1 for item in items if item.sentiment == "bullish")
    negative = sum(1 for item in items if item.sentiment == "bearish")
    neutral = len(items) - positive - negative
    total = positive + negative
    score = round((positive - negative) / total, 3) if total else 0.0
    label = "bullish" if score > 0.15 else "bearish" if score < -0.15 else "neutral"
    confidence = round(min(1.0, len(items) / 20) * (1 - abs(score) * 0.3), 3)
    return {
        "label": label,
        "score": score,
        "positive": positive,
        "negative": negative,
        "neutral": neutral,
        "sample_size": len(items),
        "confidence": confidence,
        "source": "Yahoo Finance headlines",
        "conflicting": positive > 0 and negative > 0 and abs(score) < 0.3,
        "items": [
            {
                "headline": item.headline,
                "source": item.source,
                "published_at": item.published_at.isoformat(),
                "sentiment": item.sentiment,
                "score": item.sentiment_score,
                "url": item.url,
            }
            for item in items[:20]
        ],
    }


async def store_sentiment_snapshot(
    session: AsyncSession, instrument_id: int | None, summary: dict[str, Any]
) -> None:
    total = summary["sample_size"]
    if total == 0:
        return
    session.add(
        SentimentSnapshot(
            instrument_id=instrument_id,
            positive=summary["positive"] / total * 100,
            negative=summary["negative"] / total * 100,
            neutral=summary["neutral"] / total * 100,
            score=summary["score"],
            sample_size=total,
            source=summary["source"],
        )
    )
    await session.commit()
