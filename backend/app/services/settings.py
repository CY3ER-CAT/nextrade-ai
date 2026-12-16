from __future__ import annotations

from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.ollama import ollama_client
from app.core.config import settings as config
from app.core.logging import get_logger
from app.database.seed import DEFAULT_SETTINGS
from app.models.entities import AuditRecord, Setting
from app.schemas.api import PaperAccountUpdate

logger = get_logger(__name__)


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
        if isinstance(value, dict):
            # A partial update keeps the fields it does not mention.
            stored = row.value if row is not None and isinstance(row.value, dict) else DEFAULT_SETTINGS.get(key)
            value = {**(stored or {}), **value}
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
    session.add(
        AuditRecord(
            action="risk.limits_updated" if payload.get("risk") else "settings.updated",
            entity="settings",
            # Key names only: values may be secret.
            details={"keys": sorted([*payload, *(f"provider_key_{name}" for name in api_keys or {})])},
        )
    )
    await session.commit()
    await apply_model_settings(session)
    return await public_settings(session)


async def apply_model_settings(session: AsyncSession) -> None:
    """Make the saved settings effective in this process (also runs at startup)."""
    values = await load_settings(session)
    ollama_client.configure(values.get("fast_mode"), values.get("deep_mode"))
    await ollama_client.use(values.get("ollama_endpoint"), values.get("ollama_model"))
    try:
        account = PaperAccountUpdate.model_validate(values.get("paper_account"))
    except ValidationError as exc:
        logger.warning("Ignoring invalid saved paper account settings: %s", exc)
    else:
        config.paper_fee_bps = account.fee_bps
        config.paper_slippage_bps = account.slippage_bps
        config.paper_initial_balance = account.initial_balance
