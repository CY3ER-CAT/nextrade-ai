"""Trade alerts: settings, channels and autopilot hooks.

Mac and Telegram senders are replaced by the autouse ``_no_live_alerts``
fixture, which records what would have been sent. The Telegram HTTP code is
tested against a mocked transport so no request leaves the machine.
"""
from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from app.autopilot.engine import Autopilot
from app.models.entities import Setting
from app.services import notifier as notifier_module
from app.services.notifier import (
    TELEGRAM_TOKEN_SETTING,
    AlertConfig,
    Notifier,
    _applescript_string,
    load_config,
    save_config,
)
from app.services.notifier import send_telegram as real_send_telegram  # bound before the autouse stub
from tests.test_autopilot import CONFIG, _analysis, _open_position, _quote, _setup


@pytest.mark.asyncio
async def test_defaults_mac_on_telegram_off(db_session) -> None:
    config = await load_config(db_session)
    assert config.mac is True and config.telegram is False
    assert config.public()["telegram_token_set"] is False


@pytest.mark.asyncio
async def test_token_is_stored_secret_and_never_public(db_session) -> None:
    config = await save_config(db_session, telegram=True, telegram_chat_id=" 42 ", telegram_token=" 123:ABC ")

    assert config.telegram_token == "123:ABC"
    assert config.telegram_chat_id == "42"
    public = config.public()
    assert public["telegram_token_set"] is True
    assert "123:ABC" not in str(public)
    row = await db_session.scalar(select(Setting).where(Setting.key == TELEGRAM_TOKEN_SETTING))
    assert row.is_secret is True


@pytest.mark.asyncio
async def test_send_uses_only_enabled_channels(_no_live_alerts) -> None:
    results = await Notifier().send(
        AlertConfig(mac=False, telegram=True, telegram_chat_id="7", telegram_token="t"), "Title", "Body"
    )

    assert results == {"dashboard": "ok", "telegram": "ok"}
    assert _no_live_alerts == [("telegram", "7", "Title\nBody")]


@pytest.mark.asyncio
async def test_a_failing_channel_is_reported_not_raised(monkeypatch) -> None:
    async def broken(*_args):
        raise RuntimeError("no network")

    monkeypatch.setattr(notifier_module, "send_mac", broken)

    results = await Notifier().send(AlertConfig(mac=True), "T", "M")

    assert results["mac"] == "no network"
    assert results["dashboard"] == "ok"


def test_applescript_quoting_cannot_break_out() -> None:
    quoted = _applescript_string('a" & do shell script "rm -rf ~" & "\\')
    assert quoted.startswith('"') and quoted.endswith('"')
    inner = quoted[1:-1]
    # Every quote inside is escaped, so the literal never ends early.
    assert inner.count('"') == inner.count('\\"')


@pytest.mark.asyncio
async def test_telegram_request_shape_and_error_hides_token(monkeypatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "good" in str(request.url):
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        notifier_module.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    await real_send_telegram("good-token", "99", "hello")
    assert seen[0].url.path == "/botgood-token/sendMessage"
    assert b'"chat_id":"99"' in seen[0].content.replace(b" ", b"")

    with pytest.raises(RuntimeError) as error:
        await real_send_telegram("secret-token", "99", "hello")
    assert "401 Unauthorized" in str(error.value)
    assert "secret-token" not in str(error.value)


@pytest.mark.asyncio
async def test_autopilot_alerts_on_buy_and_sell(db_session, monkeypatch, _no_live_alerts) -> None:
    from app.services.notifier import notifier

    portfolio, instrument = await _setup(db_session)
    _quote(monkeypatch, 100.0)
    _analysis(monkeypatch)

    await Autopilot().run_cycle(db_session, CONFIG)
    await notifier.drain()

    assert any(kind == "mac" and title == "NEXTRADE bought AAPL" for kind, title, _ in _no_live_alerts)
    buy_message = next(message for _, title, message in _no_live_alerts if title == "NEXTRADE bought AAPL")
    assert " at $100.0" in buy_message and "(paper)" in buy_message  # fill includes slippage
    assert "stop $95.00" in buy_message and "target $110.00" in buy_message

    _no_live_alerts.clear()
    _quote(monkeypatch, 111.0)
    await Autopilot().run_cycle(db_session, CONFIG)
    await notifier.drain()

    sell = [entry for entry in _no_live_alerts if entry[1] == "NEXTRADE sold AAPL"]
    assert sell, _no_live_alerts
    assert "take-profit hit" in sell[0][2]
    assert "Result: +$" in sell[0][2]


def test_alerts_api_never_returns_the_token(client) -> None:
    from app.core.config import settings

    base = f"{settings.api_prefix}/alerts"
    body = client.put(base, json={"mac": False, "telegram_token": "999:SECRET"}).json()
    assert body["mac"] is False and body["telegram_token_set"] is True
    assert "SECRET" not in client.get(base).text
    assert "SECRET" not in client.get(f"{settings.api_prefix}/settings").text
    result = client.post(f"{base}/test").json()
    assert result["results"]["dashboard"] == "ok"
    client.put(base, json={"mac": True, "telegram_token": ""})
