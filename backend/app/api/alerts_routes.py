from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.models.entities import AuditRecord
from app.services.notifier import find_telegram_chat_id, load_config, notifier, save_config

router = APIRouter(prefix="/alerts", tags=["alerts"])


class AlertsUpdate(BaseModel):
    mac: bool | None = None
    telegram: bool | None = None
    telegram_chat_id: str | None = Field(default=None, max_length=64)
    # Write-only: never returned. An empty string clears the saved token.
    telegram_token: str | None = Field(default=None, max_length=200)


@router.get("")
async def get_alerts(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return (await load_config(session)).public()


@router.put("")
async def update_alerts(payload: AlertsUpdate, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    config = await save_config(session, **payload.model_dump())
    session.add(
        AuditRecord(
            action="settings.alerts",
            entity="settings",
            # Record that the token changed, never its value.
            details={**config.public(), "telegram_token_changed": payload.telegram_token is not None},
        )
    )
    await session.commit()
    return config.public()


@router.post("/test")
async def test_alerts(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    config = await load_config(session)
    results = await notifier.send(
        config,
        "NEXTRADE test alert",
        "Alerts are working. You will get a message like this for every autopilot buy and sell.",
    )
    return {"results": results, "ok": all(value == "ok" for value in results.values())}


@router.post("/telegram/find-chat")
async def telegram_find_chat(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Find the chat id from the latest message sent to the bot, and save it."""
    config = await load_config(session)
    try:
        chat_id = await find_telegram_chat_id(config.telegram_token)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Could not reach Telegram") from exc
    if chat_id is None:
        raise HTTPException(
            status_code=404,
            detail="No messages found. Open your bot in Telegram, send it any message, then try again.",
        )
    config = await save_config(session, telegram_chat_id=chat_id)
    return config.public()
