from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from app.market_data.yahoo import MarketFrame, Quote, SUPPORTED_TIMEFRAMES, YahooFinanceProvider
from app.models.entities import Instrument


class MarketDataService:
    def __init__(self) -> None:
        self.provider = YahooFinanceProvider()

    async def close(self) -> None:
        await self.provider.close()

    async def quote(self, instrument: Instrument) -> Quote:
        return await self.provider.fetch_quote(instrument.provider_symbol, instrument.name)

    async def quotes(self, instruments: list[Instrument]) -> dict[str, Quote]:
        results = await asyncio.gather(
            *(self.quote(instrument) for instrument in instruments), return_exceptions=True
        )
        output: dict[str, Quote] = {}
        for instrument, result in zip(instruments, results, strict=False):
            if isinstance(result, Quote):
                output[instrument.symbol] = result
        return output

    async def candles(
        self, instrument: Instrument, timeframe: str = "1d", limit: int = 300
    ) -> MarketFrame:
        if timeframe not in SUPPORTED_TIMEFRAMES:
            timeframe = "1d"
        return await self.provider.fetch_candles(
            instrument.provider_symbol, timeframe=timeframe, limit=limit
        )

    async def quotes_payload(
        self, instruments: list[Instrument], asset_class: str | None = None
    ) -> list[dict[str, Any]]:
        quotes = await self.quotes(instruments)
        rows = []
        for instrument in instruments:
            if asset_class and instrument.asset_class != asset_class:
                continue
            quote = quotes.get(instrument.symbol)
            if quote is None:
                continue
            row = quote.as_dict()
            row.update(
                {
                    "id": instrument.id,
                    "asset_class": instrument.asset_class,
                    "sector": instrument.sector,
                    "provider": instrument.provider,
                }
            )
            rows.append(row)
        return rows

    async def market_status(self) -> dict[str, Any]:
        return {
            "provider": "Yahoo Finance",
            "status": "connected",
            "supported_timeframes": SUPPORTED_TIMEFRAMES,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "note": "Public delayed quotes. Values are marked DEMO when fallback data is used.",
        }


market_data = MarketDataService()
