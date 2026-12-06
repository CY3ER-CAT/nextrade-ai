from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.ollama import ollama_client
from app.database.seed import DEFAULT_SETTINGS
from app.models.entities import Setting


SECRET_MASK = "••••••••"


async def load_settings(session: AsyncSession) -> dict[str, Any]:
    rows = list(await session.scalars(select(Setting)))
    values = {row.key: row.value for row in rows}
    for key, value in DEFAULT_SETTINGS.items():
        values.setdefault(key, value)
    return values


async def public_settings(session: AsyncSession) -> dict[str, Any]:
    rows = list(await session.scalars(select(Setting)))
    values: dict[str, Any] = {}
    for row in rows:
        values[row.key] = SECRET_MASK if row.is_secret and row.value else row.value
    for key, value in DEFAULT_SETTINGS.items():
        values.setdefault(key, value)
    return values


async def update_settings(session: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    api_keys = payload.pop("provider_api_keys", None)
    for key, value in payload.items():
        if value is None:
            continue
        row = await session.scalar(select(Setting).where(Setting.key == key))
        if row is None:
            session.add(Setting(key=key, value=value))
        else:
            row.value = value
    if api_keys:
        for provider, value in api_keys.items():
            if not value or value == SECRET_MASK:
                continue
            key = f"provider_key_{provider}"
            row = await session.scalar(select(Setting).where(Setting.key == key))
            if row is None:
                session.add(Setting(key=key, value=value, is_secret=True))
            else:
                row.value = value
                row.is_secret = True
    await session.commit()
    values = await load_settings(session)
    ollama_client.configure(values.get("fast_mode"), values.get("deep_mode"))
    return await public_settings(session)


async def apply_model_settings(session: AsyncSession) -> None:
    values = await load_settings(session)
    ollama_client.configure(values.get("fast_mode"), values.get("deep_mode"))
