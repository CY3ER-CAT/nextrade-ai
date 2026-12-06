from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = PROJECT_ROOT / "data"
LOG_DIR = PROJECT_ROOT / "logs"
DOCS_DIR = PROJECT_ROOT / "docs"


def _load_dotenv() -> None:
    env_file = PROJECT_ROOT / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

DATA_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(slots=True)
class Settings:
    app_name: str = "NEXTRADE AI"
    version: str = "1.0.0"
    environment: str = os.getenv("NEXTRADE_ENV", "development")
    api_prefix: str = "/api/v1"
    database_url: str = os.getenv(
        "NEXTRADE_DATABASE_URL",
        f"sqlite+aiosqlite:///{(DATA_DIR / 'nextrade.db').as_posix()}",
    )
    redis_url: str | None = os.getenv("NEXTRADE_REDIS_URL") or None
    ollama_url: str = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
    ollama_fast_timeout_s: float = float(os.getenv("OLLAMA_FAST_TIMEOUT_S", "12"))
    ollama_deep_timeout_s: float = float(os.getenv("OLLAMA_DEEP_TIMEOUT_S", "90"))
    ollama_num_ctx: int = int(os.getenv("OLLAMA_NUM_CTX", "4096"))
    cors_origins: list[str] = field(
        default_factory=lambda: _split_csv(
            os.getenv(
                "NEXTRADE_CORS_ORIGINS",
                "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173",
            )
        )
    )
    api_key: str | None = os.getenv("NEXTRADE_API_KEY") or None
    paper_initial_balance: float = float(os.getenv("PAPER_INITIAL_BALANCE", "100000"))
    paper_fee_bps: float = float(os.getenv("PAPER_FEE_BPS", "5"))
    paper_slippage_bps: float = float(os.getenv("PAPER_SLIPPAGE_BPS", "2"))
    auto_scan_on_startup: bool = os.getenv("NEXTRADE_AUTO_SCAN", "false").lower() == "true"
    warm_on_startup: bool = os.getenv("NEXTRADE_WARM_ON_STARTUP", "true").lower() == "true"
    demo_fallback: bool = os.getenv("NEXTRADE_DEMO_FALLBACK", "true").lower() == "true"
    risk: dict[str, float] = field(
        default_factory=lambda: {
            "max_risk_per_trade_pct": float(os.getenv("RISK_MAX_TRADE_PCT", "1.0")),
            "max_daily_loss_pct": float(os.getenv("RISK_MAX_DAILY_LOSS_PCT", "2.0")),
            "max_drawdown_pct": float(os.getenv("RISK_MAX_DRAWDOWN_PCT", "10.0")),
            "max_open_positions": int(os.getenv("RISK_MAX_POSITIONS", "5")),
            "max_exposure_pct": float(os.getenv("RISK_MAX_EXPOSURE_PCT", "60.0")),
            "max_concentration_pct": float(os.getenv("RISK_MAX_CONCENTRATION_PCT", "25.0")),
            "max_leverage": float(os.getenv("RISK_MAX_LEVERAGE", "1.0")),
        }
    )


settings = Settings()
