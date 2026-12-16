"""Shared builders for offline tests."""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pandas as pd

from app.market_data.yahoo import Quote

API = "/api/v1"


def frame(closes, *, spread: float = 0.6, volume: float = 1_500_000.0, freq: str = "D") -> pd.DataFrame:
    close = np.asarray(closes, dtype=float)
    open_ = np.r_[close[0], close[:-1]]
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2025-01-02", periods=len(close), freq=freq, tz="UTC"),
            "open": open_,
            "high": np.maximum(open_, close) + spread,
            "low": np.minimum(open_, close) - spread,
            "close": close,
            "volume": np.full(len(close), volume),
        }
    )


def live_quote(symbol: str, price: float, *, demo: bool = False) -> Quote:
    return Quote(
        symbol=symbol, name=symbol, price=price, previous_close=price, change=0.0, change_pct=0.0,
        volume=1000.0, currency="USD", exchange="TEST", market_state="REGULAR",
        source="DEMO DATA" if demo else "test", is_demo=demo,
        timestamp=datetime.now(timezone.utc), freshness_seconds=0,
    )


def stub_quotes(monkeypatch, price: float, *, demo: bool = False) -> None:
    from app.market_data.service import market_data

    async def fake(symbol, name=""):
        return live_quote(symbol, price, demo=demo)

    monkeypatch.setattr(market_data.provider, "fetch_quote", fake)


def _walk(seed: int, drift: float, vol: float, n: int = 260, start: float = 100.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return start * np.exp(np.cumsum(rng.normal(drift, vol, n)))


_T = np.arange(260)

# Market shapes the engines must survive: trends, chop, shocks, tiny and huge prices.
MARKETS: dict[str, pd.DataFrame] = {
    "uptrend": frame(100 + _T * 0.4 + 2 * np.sin(_T / 5)),
    "downtrend": frame(250 - _T * 0.5 + 2 * np.sin(_T / 5)),
    "sideways": frame(100 + 5 * np.sin(_T / 8)),
    "flat": frame(np.full(260, 100.0), spread=0.0),
    "random_walk": frame(_walk(1, 0.0, 0.015)),
    "high_volatility": frame(_walk(2, 0.0, 0.06), spread=3.0),
    "crash": frame(np.r_[_walk(3, 0.001, 0.01, 200), _walk(4, -0.04, 0.03, 60, 100.0)]),
    "spike": frame(np.r_[np.full(230, 100.0) + np.sin(_T[:230]), np.linspace(101, 180, 30)]),
    "forex": frame(_walk(5, 0.0, 0.0008, start=1.08), spread=0.0004, volume=0.0),
    "bitcoin": frame(_walk(6, 0.0005, 0.02, start=90_000), spread=400.0),
    "penny": frame(_walk(7, 0.0, 0.03, start=0.5), spread=0.01),
}
