"""Trade alerts: dashboard, Mac notification, Telegram.

Alerts are best-effort. A failing channel is logged and never interrupts
trading, and sending runs in the background so a slow network cannot delay
an autopilot cycle.

Settings (``Setting`` rows):
- ``alerts``: ``{"mac": bool, "telegram": bool, "telegram_chat_id": str}``
- ``telegram_bot_token``: secret, masked in every API response.
"""
from __future__ import annotations

import asyncio
import sys
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger

logger = get_logger(__name__)

ALERTS_SETTING = "alerts"
TELEGRAM_TOKEN_SETTING = "telegram_bot_token"
TELEGRAM_API = "https://api.telegram.org"
SEND_TIMEOUT_S = 10.0


@dataclass(slots=True)
class AlertConfig:
    mac: bool = True
    telegram: bool = False
    telegram_chat_id: str = ""
    telegram_token: str = field(default="", repr=False)

    def public(self) -> dict[str, Any]:
        return {
            "mac": self.mac,
            "telegram": self.telegram,
            "telegram_chat_id": self.telegram_chat_id,
            "telegram_token_set": bool(self.telegram_token),
            "mac_supported": sys.platform == "darwin",
        }


async def load_config(session: AsyncSession) -> AlertConfig:
    from app.models.entities import Setting

    rows = {
        row.key: row.value
        for row in await session.scalars(
            select(Setting).where(Setting.key.in_([ALERTS_SETTING, TELEGRAM_TOKEN_SETTING]))
        )
    }
    value = rows.get(ALERTS_SETTING)
    value = value if isinstance(value, dict) else {}
    token = rows.get(TELEGRAM_TOKEN_SETTING)
    return AlertConfig(
        mac=bool(value.get("mac", True)),
        telegram=bool(value.get("telegram", False)),
        telegram_chat_id=str(value.get("telegram_chat_id") or ""),
        telegram_token=token if isinstance(token, str) else "",
    )


async def save_config(
    session: AsyncSession,
    *,
    mac: bool | None = None,
    telegram: bool | None = None,
    telegram_chat_id: str | None = None,
    telegram_token: str | None = None,
) -> AlertConfig:
    from app.models.entities import Setting

    current = await load_config(session)
    value = {
        "mac": current.mac if mac is None else mac,
        "telegram": current.telegram if telegram is None else telegram,
        "telegram_chat_id": current.telegram_chat_id if telegram_chat_id is None else telegram_chat_id.strip(),
    }
    row = await session.scalar(select(Setting).where(Setting.key == ALERTS_SETTING))
    if row is None:
        session.add(Setting(key=ALERTS_SETTING, value=value))
    else:
        row.value = value
    if telegram_token is not None:
        token_row = await session.scalar(select(Setting).where(Setting.key == TELEGRAM_TOKEN_SETTING))
        if token_row is None:
            session.add(Setting(key=TELEGRAM_TOKEN_SETTING, value=telegram_token.strip(), is_secret=True))
        else:
            token_row.value = telegram_token.strip()
            token_row.is_secret = True
    await session.commit()
    return await load_config(session)


# ── channels ──────────────────────────────────────────────────────────────────


def _applescript_string(text: str) -> str:
    """Quote text as an AppleScript string literal (no injection)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


async def send_mac(title: str, message: str) -> None:
    if sys.platform != "darwin":
        raise RuntimeError("Mac notifications only work on macOS")
    script = (
        f"display notification {_applescript_string(message[:240])} "
        f"with title {_applescript_string(title[:80])} sound name \"Glass\""
    )
    process = await asyncio.create_subprocess_exec(
        "osascript", "-e", script,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=SEND_TIMEOUT_S)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise RuntimeError("osascript timed out") from None
    if process.returncode != 0:
        raise RuntimeError(stderr.decode(errors="replace").strip()[:200] or "osascript failed")


async def send_telegram(token: str, chat_id: str, text: str) -> None:
    if not token or not chat_id:
        raise RuntimeError("Telegram bot token and chat id are required")
    async with httpx.AsyncClient(timeout=SEND_TIMEOUT_S) as client:
        response = await client.post(
            f"{TELEGRAM_API}/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True},
        )
    if response.status_code != 200:
        # Never echo the URL: it contains the token.
        description = ""
        try:
            description = str(response.json().get("description", ""))
        except ValueError:
            pass
        raise RuntimeError(f"Telegram returned {response.status_code} {description}".strip())


async def find_telegram_chat_id(token: str) -> str | None:
    """The chat id of the most recent message sent to the bot, if any."""
    if not token:
        raise RuntimeError("Save the bot token first")
    async with httpx.AsyncClient(timeout=SEND_TIMEOUT_S) as client:
        response = await client.get(f"{TELEGRAM_API}/bot{token}/getUpdates")
    if response.status_code != 200:
        raise RuntimeError(f"Telegram returned {response.status_code}: check the bot token")
    updates = response.json().get("result") or []
    for update in reversed(updates):
        message = update.get("message") or update.get("channel_post") or {}
        chat = message.get("chat") or {}
        if "id" in chat:
            return str(chat["id"])
    return None


# ── dispatch ──────────────────────────────────────────────────────────────────


class Notifier:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()

    async def send(self, config: AlertConfig, title: str, message: str) -> dict[str, str]:
        """Send to every enabled channel; return per-channel "ok" or the error."""
        from app.services.events import events

        results: dict[str, str] = {}
        try:
            await events.publish("alerts", {"type": "alert", "title": title, "message": message})
            results["dashboard"] = "ok"
        except Exception as exc:  # pragma: no cover - publish swallows socket errors
            results["dashboard"] = str(exc)
        if config.mac:
            try:
                await send_mac(title, message)
                results["mac"] = "ok"
            except Exception as exc:
                results["mac"] = str(exc)
        if config.telegram:
            try:
                await send_telegram(config.telegram_token, config.telegram_chat_id, f"{title}\n{message}")
                results["telegram"] = "ok"
            except Exception as exc:
                results["telegram"] = str(exc)
        for channel, outcome in results.items():
            if outcome != "ok":
                logger.warning("Alert via %s failed: %s", channel, outcome)
        return results

    async def notify(self, title: str, message: str, session: AsyncSession | None = None) -> None:
        """Load settings and send in the background; never raises."""
        from app.database.session import SessionLocal

        try:
            if session is not None:
                config = await load_config(session)
            else:
                async with SessionLocal() as own_session:
                    config = await load_config(own_session)
        except Exception as exc:
            logger.warning("Alert settings unavailable: %s", exc)
            return
        task = asyncio.create_task(self.send(config, title, message))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait for in-flight alerts (used on shutdown and in tests)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


notifier = Notifier()
