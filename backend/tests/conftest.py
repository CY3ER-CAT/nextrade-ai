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
