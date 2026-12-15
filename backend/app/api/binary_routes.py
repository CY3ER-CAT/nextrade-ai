from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.binary.engine import (
    TIMEFRAME_MINUTES,
    BinaryConfig,
    binary_engine,
    load_config,
    save_config,
    signal_dict,
)
from app.binary.learning import learning_report
from app.binary.strategies import STRATEGIES, break_even_win_rate
from app.database.session import get_db
from app.models.entities import AuditRecord, BinarySignal

router = APIRouter(prefix="/binary", tags=["binary"])

QUOTEX_STATUS = {
    "connected": False,
    "state": "NOT CONNECTED",
    "reason": (
        "Quotex publishes no official API, so no account connection or automatic "
        "trading is possible without breaking its terms. NEXTRADE works signal-only: "
        "it measures every signal and you decide whether to trade."
    ),
    "regulatory_note": (
        "Quotex is on the Reserve Bank of India's Alert List of unauthorised forex "
        "trading platforms. Residents of India may face penalties under FEMA for using it."
    ),
    "data_source": "Yahoo Finance (delayed or near-real-time; may differ from any broker's prices)",
}


class BinaryUpdate(BaseModel):
    symbols: list[str] | None = Field(default=None, max_length=12)
    timeframes: list[Literal["1m", "5m", "15m"]] | None = None
    expiry_candles: int | None = Field(default=None, ge=1, le=5)
    payout_pct: float | None = Field(default=None, ge=50, le=100)
    ai_review: bool | None = None
    ai_max_per_hour: int | None = Field(default=None, ge=0, le=60)
    alerts: bool | None = None


class BacktestRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9^.=\-]+$")
    timeframe: Literal["1m", "5m", "15m"] = "5m"
    expiry_candles: int = Field(default=1, ge=1, le=5)
    payout_pct: float = Field(default=85.0, ge=50, le=100)


async def _status(session: AsyncSession) -> dict[str, Any]:
    config = await load_config(session)
    open_signals = list(
        await session.scalars(
            select(BinarySignal).where(BinarySignal.status == "OPEN").order_by(desc(BinarySignal.entry_time))
        )
    )
    return {
        "config": asdict(config),
        "running": binary_engine.running,
        "busy": binary_engine.busy,
        "ticks": binary_engine.ticks,
        "last_tick_at": binary_engine.last_tick_at.isoformat() if binary_engine.last_tick_at else None,
        "break_even_pct": round(break_even_win_rate(config.payout_pct) * 100, 2),
        "open": [signal_dict(signal) for signal in open_signals],
        "log": list(binary_engine.log)[-60:],
        "strategies": list(STRATEGIES),
        "quotex": QUOTEX_STATUS,
    }


@router.get("")
async def status(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _status(session)


@router.put("")
async def update(payload: BinaryUpdate, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    current = asdict(await load_config(session))
    changes = {key: value for key, value in payload.model_dump().items() if value is not None}
    config = BinaryConfig.from_dict({**current, **changes})
    await save_config(session, config)
    session.add(AuditRecord(action="binary.settings", entity="settings", details=asdict(config)))
    await session.commit()
    return await _status(session)


async def _set_enabled(session: AsyncSession, enabled: bool) -> dict[str, Any]:
    config = await load_config(session)
    config.enabled = enabled
    await save_config(session, config)
    session.add(AuditRecord(action="binary.start" if enabled else "binary.stop", entity="binary_engine", details={}))
    await session.commit()
    if enabled:
        binary_engine.start()
        binary_engine.wake()
    else:
        await binary_engine.stop()
    return await _status(session)


@router.post("/start")
async def start(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _set_enabled(session, True)


@router.post("/stop")
async def stop(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _set_enabled(session, False)


@router.post("/scan-once")
async def scan_once(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    if binary_engine.busy:
        raise HTTPException(status_code=409, detail="A scan is already running")
    result = await binary_engine.tick(session, await load_config(session))
    return {**result, "status": await _status(session)}


@router.get("/signals")
async def signals(
    limit: int = 100, include_shadow: bool = True, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    query = select(BinarySignal).order_by(desc(BinarySignal.entry_time)).limit(min(max(limit, 1), 500))
    if not include_shadow:
        query = query.where(BinarySignal.shadow.is_(False))
    return {"signals": [signal_dict(signal) for signal in await session.scalars(query)]}


@router.get("/stats")
async def stats(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    config = await load_config(session)
    return await learning_report(session, config.payout_pct)


@router.post("/backtest")
async def backtest(payload: BacktestRequest) -> dict[str, Any]:
    import pandas as pd

    from app.binary.backtest import run_backtest
    from app.binary.strategies import completed_bars
    from app.market_data.service import market_data

    frame = await market_data.provider.fetch_candles(payload.symbol.upper(), timeframe=payload.timeframe, limit=5000)
    if frame.is_demo:
        raise HTTPException(status_code=502, detail="No live market data for this symbol; backtests never use simulated data")
    bars = completed_bars(frame.dataframe, TIMEFRAME_MINUTES[payload.timeframe], pd.Timestamp.now(tz="UTC"))
    if len(bars) < 200:
        raise HTTPException(status_code=422, detail=f"Only {len(bars)} candles available; need at least 200")
    result = run_backtest(bars, expiry_bars=payload.expiry_candles, payout_pct=payload.payout_pct)
    return {"symbol": payload.symbol.upper(), "timeframe": payload.timeframe, "source": frame.source, **result}


@router.get("/quotex")
async def quotex() -> dict[str, Any]:
    return QUOTEX_STATUS
