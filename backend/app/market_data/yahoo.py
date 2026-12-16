from __future__ import annotations

import asyncio
import hashlib
import math
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import numpy as np
import pandas as pd

from app.core.logging import get_logger

logger = get_logger(__name__)

TIMEFRAME_MAP: dict[str, tuple[str, str, int]] = {
    # timeframe: (yahoo interval, yahoo range, cache ttl seconds)
    "1m": ("1m", "1d", 20),
    "5m": ("5m", "5d", 45),
    "15m": ("15m", "5d", 90),
    "30m": ("30m", "1mo", 180),
    "1h": ("60m", "3mo", 300),
    "4h": ("60m", "6mo", 600),
    "1d": ("1d", "1y", 900),
    "1wk": ("1wk", "5y", 3600),
}

SUPPORTED_TIMEFRAMES = list(TIMEFRAME_MAP.keys())


@dataclass(slots=True)
class MarketFrame:
    symbol: str
    timeframe: str
    dataframe: pd.DataFrame
    source: str
    is_demo: bool
    meta: dict[str, Any]


@dataclass(slots=True)
class Quote:
    symbol: str
    name: str
    price: float
    previous_close: float
    change: float
    change_pct: float
    volume: float
    currency: str
    exchange: str
    market_state: str
    source: str
    is_demo: bool
    timestamp: datetime
    freshness_seconds: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "price": round(self.price, 4),
            "previous_close": round(self.previous_close, 4),
            "change": round(self.change, 4),
            "change_pct": round(self.change_pct, 4),
            "volume": self.volume,
            "currency": self.currency,
            "exchange": self.exchange,
            "market_state": self.market_state,
            "source": self.source,
            "is_demo": self.is_demo,
            "timestamp": self.timestamp.isoformat(),
            "freshness_seconds": self.freshness_seconds,
        }


def _aged(quote: Quote) -> Quote:
    """A cached quote with its age measured now, not when it was fetched."""
    age = (datetime.now(timezone.utc) - quote.timestamp).total_seconds()
    return replace(quote, freshness_seconds=max(0, int(age)))


class YahooFinanceProvider:
    """Public, credential-free Yahoo Finance chart adapter with explicit demo fallback."""

    BASE_URL = "https://query1.finance.yahoo.com"
    SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._quote_cache: dict[str, tuple[float, Quote]] = {}
        self._frame_cache: dict[tuple[str, str], tuple[float, MarketFrame]] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        async with self._lock:
            if self._client is None or self._client.is_closed:
                self._client = httpx.AsyncClient(
                    timeout=httpx.Timeout(15.0, connect=8.0),
                    headers={
                        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 NEXTRADE-AI/1.0",
                        "Accept": "application/json,text/plain,*/*",
                    },
                    follow_redirects=True,
                )
            return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    async def fetch_quote(self, symbol: str, name: str = "") -> Quote:
        now = time.monotonic()
        cached = self._quote_cache.get(symbol)
        if cached and now - cached[0] < 20:
            return _aged(cached[1])

        try:
            client = await self._get_client()
            params = {"range": "1d", "interval": "5m", "includePrePost": "false"}
            response = await client.get(
                f"{self.BASE_URL}/v8/finance/chart/{symbol}", params=params
            )
            response.raise_for_status()
            payload = response.json()
            result = payload["chart"]["result"][0]
            meta = result.get("meta", {})
            price = float(meta.get("regularMarketPrice") or meta.get("previousClose") or 0)
            if not math.isfinite(price) or price <= 0:
                raise ValueError("No usable price returned")
            previous = float(meta.get("previousClose") or meta.get("chartPreviousClose") or price)
            change = price - previous
            change_pct = (change / previous * 100) if previous else 0
            volume = float(meta.get("regularMarketVolume") or 0)
            ts = datetime.fromtimestamp(
                int(meta.get("regularMarketTime") or time.time()), tz=timezone.utc
            )
            quote = Quote(
                symbol=symbol,
                name=name or meta.get("longName") or meta.get("shortName") or symbol,
                price=price,
                previous_close=previous,
                change=change,
                change_pct=change_pct,
                volume=volume,
                currency=meta.get("currency", "USD"),
                exchange=meta.get("fullExchangeName") or meta.get("exchangeName", ""),
                market_state=meta.get("marketState", "UNKNOWN"),
                source="Yahoo Finance",
                is_demo=False,
                timestamp=ts,
                freshness_seconds=max(0, int((datetime.now(timezone.utc) - ts).total_seconds())),
            )
            self._quote_cache[symbol] = (now, quote)
            return quote
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("Yahoo quote failed for %s: %s", symbol, exc)
            cached = self._quote_cache.get(symbol)
            if cached and not cached[1].is_demo:
                return _aged(cached[1])
            quote = self._demo_quote(symbol, name)
            self._quote_cache[symbol] = (now, quote)
            return quote

    async def fetch_candles(
        self, symbol: str, timeframe: str = "1d", limit: int = 300
    ) -> MarketFrame:
        timeframe = timeframe if timeframe in TIMEFRAME_MAP else "1d"
        key = (symbol, timeframe)
        now = time.monotonic()
        cached = self._frame_cache.get(key)
        ttl = TIMEFRAME_MAP[timeframe][2]
        if cached and now - cached[0] < ttl:
            frame = cached[1]
            return MarketFrame(
                symbol=frame.symbol,
                timeframe=frame.timeframe,
                dataframe=frame.dataframe.tail(limit).reset_index(drop=True),
                source=frame.source,
                is_demo=frame.is_demo,
                meta=frame.meta,
            )

        interval, range_, _ = TIMEFRAME_MAP[timeframe]
        try:
            client = await self._get_client()
            response = await client.get(
                f"{self.BASE_URL}/v8/finance/chart/{symbol}",
                params={
                    "range": range_,
                    "interval": interval,
                    "includePrePost": "false",
                    "events": "div,split",
                },
            )
            response.raise_for_status()
            payload = response.json()
            result = payload["chart"]["result"][0]
            meta = result.get("meta", {})
            timestamps = result.get("timestamp") or []
            quote = (result.get("indicators", {}).get("quote") or [{}])[0]
            rows = []
            for idx, ts in enumerate(timestamps):
                try:
                    o = quote["open"][idx]
                    h = quote["high"][idx]
                    l = quote["low"][idx]
                    c = quote["close"][idx]
                    v = quote["volume"][idx]
                except (KeyError, IndexError, TypeError):
                    continue
                if None in (o, h, l, c):
                    continue
                rows.append(
                    {
                        "timestamp": datetime.fromtimestamp(int(ts), tz=timezone.utc),
                        "open": float(o),
                        "high": float(h),
                        "low": float(l),
                        "close": float(c),
                        "volume": float(v or 0),
                    }
                )
            if not rows:
                raise ValueError("No usable OHLCV rows returned")
            df = pd.DataFrame(rows).drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
            df = df.reset_index(drop=True)
            if timeframe == "4h":
                indexed = df.set_index("timestamp")
                df = (
                    indexed.resample("4h")
                    .agg(
                        {
                            "open": "first",
                            "high": "max",
                            "low": "min",
                            "close": "last",
                            "volume": "sum",
                        }
                    )
                    .dropna()
                    .reset_index()
                )
            frame = MarketFrame(
                symbol=symbol,
                timeframe=timeframe,
                dataframe=df,
                source="Yahoo Finance",
                is_demo=False,
                meta={
                    "currency": meta.get("currency", "USD"),
                    "exchange": meta.get("fullExchangeName") or meta.get("exchangeName", ""),
                    "name": meta.get("longName") or meta.get("shortName") or symbol,
                    "timezone": meta.get("exchangeTimezoneName", "UTC"),
                    "market_state": meta.get("marketState", "UNKNOWN"),
                    "regular_market_price": meta.get("regularMarketPrice"),
                },
            )
            self._frame_cache[key] = (now, frame)
            return MarketFrame(
                symbol=symbol,
                timeframe=timeframe,
                dataframe=df.tail(limit).reset_index(drop=True),
                source=frame.source,
                is_demo=False,
                meta=frame.meta,
            )
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("Yahoo candles failed for %s/%s: %s", symbol, timeframe, exc)
            if cached and not cached[1].is_demo:
                frame = cached[1]
                return MarketFrame(
                    symbol=symbol,
                    timeframe=timeframe,
                    dataframe=frame.dataframe.tail(limit).reset_index(drop=True),
                    source=frame.source,
                    is_demo=frame.is_demo,
                    meta=frame.meta,
                )
            df = self._demo_candles(symbol, timeframe, max(limit, 300))
            frame = MarketFrame(
                symbol=symbol,
                timeframe=timeframe,
                dataframe=df,
                source="DEMO DATA",
                is_demo=True,
                meta={"name": symbol, "market_state": "DEMO", "timezone": "UTC"},
            )
            # Retry the provider in 20 seconds, not after the full cache time.
            self._frame_cache[key] = (now - ttl + 20, frame)
            return MarketFrame(
                symbol=symbol,
                timeframe=timeframe,
                dataframe=df.tail(limit).reset_index(drop=True),
                source=frame.source,
                is_demo=True,
                meta=frame.meta,
            )

    async def search_news(self, symbol: str, count: int = 8) -> list[dict[str, Any]]:
        try:
            client = await self._get_client()
            response = await client.get(
                self.SEARCH_URL,
                params={"q": symbol, "newsCount": count, "quotesCount": 0},
            )
            response.raise_for_status()
            payload = response.json()
            items = []
            for item in payload.get("news", [])[:count]:
                published = datetime.fromtimestamp(
                    int(item.get("providerPublishTime") or time.time()), tz=timezone.utc
                )
                items.append(
                    {
                        "headline": item.get("title", ""),
                        "url": item.get("link", ""),
                        "source": item.get("publisher", "Yahoo Finance"),
                        "published_at": published,
                        "summary": item.get("summary", ""),
                        "is_demo": False,
                    }
                )
            return items
        except Exception as exc:  # pragma: no cover - network dependent
            logger.warning("Yahoo news failed for %s: %s", symbol, exc)
            return []

    def _seed(self, symbol: str) -> int:
        return int(hashlib.sha256(symbol.encode()).hexdigest()[:8], 16)

    def _demo_candles(self, symbol: str, timeframe: str, count: int) -> pd.DataFrame:
        seed = self._seed(symbol)
        rng = np.random.default_rng(seed)
        base = 40 + (seed % 400)
        if symbol.startswith("^") or symbol.endswith("=X"):
            base = 4000 + (seed % 4000)
        if "BTC" in symbol:
            base = 65000 + (seed % 25000)
        interval_minutes = {
            "1m": 1,
            "5m": 5,
            "15m": 15,
            "30m": 30,
            "1h": 60,
            "4h": 240,
            "1d": 1440,
            "1wk": 10080,
        }.get(timeframe, 1440)
        now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        timestamps = [now - timedelta(minutes=interval_minutes * (count - i)) for i in range(count)]
        drift = 0.00015 if seed % 3 else -0.0001
        returns = rng.normal(drift, 0.012, count)
        closes = base * np.exp(np.cumsum(returns))
        opens = np.r_[closes[0], closes[:-1]] * (1 + rng.normal(0, 0.0015, count))
        highs = np.maximum(opens, closes) * (1 + np.abs(rng.normal(0, 0.004, count)))
        lows = np.minimum(opens, closes) * (1 - np.abs(rng.normal(0, 0.004, count)))
        volumes = rng.integers(500_000, 8_000_000, count).astype(float)
        return pd.DataFrame(
            {
                "timestamp": timestamps,
                "open": opens,
                "high": highs,
                "low": lows,
                "close": closes,
                "volume": volumes,
            }
        )

    def _demo_quote(self, symbol: str, name: str) -> Quote:
        frame = self._demo_candles(symbol, "1d", 3)
        price = float(frame["close"].iloc[-1])
        previous = float(frame["close"].iloc[-2])
        change = price - previous
        return Quote(
            symbol=symbol,
            name=name or symbol,
            price=price,
            previous_close=previous,
            change=change,
            change_pct=(change / previous * 100) if previous else 0,
            volume=float(frame["volume"].iloc[-1]),
            currency="USD",
            exchange="DEMO",
            market_state="DEMO",
            source="DEMO DATA",
            is_demo=True,
            timestamp=datetime.now(timezone.utc),
            freshness_seconds=0,
        )
