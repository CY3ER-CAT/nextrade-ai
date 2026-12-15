from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.autopilot.engine import AutopilotConfig, autopilot, load_config, save_config
from app.database.session import get_db
from app.models.entities import AuditRecord

router = APIRouter(prefix="/autopilot", tags=["autopilot"])


class AutopilotUpdate(BaseModel):
    interval_minutes: int | None = Field(default=None, ge=1, le=1440)
    timeframe: Literal["15m", "30m", "1h", "4h", "1d"] | None = None
    use_ai_judge: bool | None = None
    max_quote_age_minutes: int | None = Field(default=None, ge=1, le=1440)


@router.get("")
async def autopilot_status(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return autopilot.status(await load_config(session))


@router.put("")
async def update_autopilot(
    payload: AutopilotUpdate, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    config = await load_config(session)
    changes = payload.model_dump(exclude_none=True)
    config = AutopilotConfig.from_dict({**config.as_dict(), **changes})
    await save_config(session, config)
    session.add(AuditRecord(action="autopilot.configure", entity="autopilot", details=changes))
    await session.commit()
    autopilot.wake()
    return autopilot.status(config)


@router.post("/start")
async def start_autopilot(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    config = await load_config(session)
    config.enabled = True
    await save_config(session, config)
    session.add(AuditRecord(action="autopilot.start", entity="autopilot", details=config.as_dict()))
    await session.commit()
    autopilot.start()
    return autopilot.status(config)


@router.post("/stop")
async def stop_autopilot(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    config = await load_config(session)
    config.enabled = False
    await save_config(session, config)
    session.add(AuditRecord(action="autopilot.stop", entity="autopilot", details={}))
    await session.commit()
    await autopilot.stop()
    return autopilot.status(config)


@router.post("/run-once")
async def run_autopilot_once(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Run one full cycle now and return its report (works while stopped too)."""
    if autopilot._lock.locked():
        raise HTTPException(status_code=409, detail="A cycle is already running.")
    report = await autopilot.run_cycle(session)
    return {"report": report, **autopilot.status(await load_config(session))}
