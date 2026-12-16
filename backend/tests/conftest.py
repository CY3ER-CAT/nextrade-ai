from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Configure an isolated database and disable startup network work before any
# application module is imported. The config module reads the environment at
# import time, so this must stay at the top of conftest.
_TMP = Path(tempfile.mkdtemp(prefix="nextrade-tests-"))
os.environ["NEXTRADE_DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["NEXTRADE_WARM_ON_STARTUP"] = "false"
os.environ["NEXTRADE_AUTO_SCAN"] = "false"
os.environ["NEXTRADE_ENV"] = "test"

import math  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402


@pytest_asyncio.fixture
async def db_session(tmp_path):
    """A fresh, fully isolated SQLite database for judge/learning tests."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.database.base import Base

    url = f"sqlite+aiosqlite:///{(tmp_path / 'judge.db').as_posix()}"
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        yield session
    await engine.dispose()


@pytest.fixture(scope="session")
def sample_candles() -> pd.DataFrame:
    """A deterministic, mildly trending series with volatility and volume."""
    length = 260
    index = np.arange(length)
    trend = 80 + index * 0.22
    wave = 4.5 * np.sin(index / 6.0) + 1.8 * np.sin(index / 2.7)
    close = trend + wave
    open_ = close - 0.6 * np.sin(index / 3.4)
    high = np.maximum(open_, close) + 0.9 + 0.35 * np.abs(np.sin(index / 5.1))
    low = np.minimum(open_, close) - 0.9 - 0.35 * np.abs(np.cos(index / 4.3))
    volume = 1_000_000 + 250_000 * (1 + np.sin(index / 4.8)) + (index % 7) * 9_000
    timestamps = pd.date_range("2025-01-02", periods=length, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _no_live_market_data(monkeypatch):
    """Tests never reach Yahoo: unstubbed quotes and candles are labelled DEMO."""
    from app.market_data.service import market_data
    from app.market_data.yahoo import YahooFinanceProvider

    async def offline(self):
        raise RuntimeError("live market data is disabled in tests")

    monkeypatch.setattr(YahooFinanceProvider, "_get_client", offline)
    market_data.provider._quote_cache.clear()
    market_data.provider._frame_cache.clear()


@pytest.fixture(autouse=True)
def _no_live_models(monkeypatch):
    """Tests never call a real model: unmocked calls behave as "AI unavailable".

    Tests that exercise the model path replace these with their own fakes.
    """
    from app.ai.claude_cli import ClaudeCliError, claude_cli
    from app.ai.ollama import ollama_client

    async def ollama_unavailable(*_args, **_kwargs):
        raise RuntimeError("live Ollama is disabled in tests")

    async def claude_unavailable(*_args, **_kwargs):
        raise ClaudeCliError("live Claude is disabled in tests")

    monkeypatch.setattr(ollama_client, "chat", ollama_unavailable)
    monkeypatch.setattr(claude_cli, "structured", claude_unavailable)


@pytest.fixture(autouse=True)
def _no_live_alerts(monkeypatch):
    """Tests never pop up Mac notifications or message Telegram."""
    from app.services import notifier as notifier_module

    sent: list[tuple[str, str, str]] = []

    async def fake_mac(title, message):
        sent.append(("mac", title, message))

    async def fake_telegram(token, chat_id, text):
        sent.append(("telegram", chat_id, text))

    monkeypatch.setattr(notifier_module, "send_mac", fake_mac)
    monkeypatch.setattr(notifier_module, "send_telegram", fake_telegram)
    return sent
