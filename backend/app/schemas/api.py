from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class AskRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class AnalyzeRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    timeframe: str = "1d"
    deep: bool = True


class WatchlistRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)


class OrderRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    side: Literal["BUY", "SELL"]
    quantity: float = Field(gt=0)
    order_type: Literal["MARKET", "LIMIT"] = "MARKET"
    limit_price: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    strategy: str = Field(default="manual", max_length=120)
    confirm_simulation: bool = True

    @field_validator("limit_price")
    @classmethod
    def limit_requires_positive(cls, value: float | None) -> float | None:
        return value


class ClosePositionRequest(BaseModel):
    confirm_simulation: bool = True


class BacktestRequest(BaseModel):
    strategy_slug: str
    symbol: str
    timeframe: str = "1d"
    initial_capital: float = Field(default=100000, gt=0)
    fees_bps: float = Field(default=5, ge=0, le=200)
    slippage_bps: float = Field(default=2, ge=0, le=200)
    risk_per_trade_pct: float = Field(default=1, gt=0, le=10)
    stop_atr_mult: float = Field(default=1.5, gt=0, le=10)
    risk_reward: float = Field(default=2, gt=0, le=10)
    max_holding_bars: int = Field(default=60, ge=1, le=500)
    min_confidence: float = Field(default=0.5, ge=0, le=1)


class RiskLimitUpdate(BaseModel):
    max_risk_per_trade_pct: float | None = Field(default=None, gt=0, le=20)
    max_daily_loss_pct: float | None = Field(default=None, gt=0, le=50)
    max_drawdown_pct: float | None = Field(default=None, gt=0, le=100)
    max_open_positions: int | None = Field(default=None, ge=1, le=100)
    max_exposure_pct: float | None = Field(default=None, gt=0, le=100)
    max_concentration_pct: float | None = Field(default=None, gt=0, le=100)
    max_leverage: float | None = Field(default=None, gt=0, le=10)


class SettingsUpdate(BaseModel):
    ollama_endpoint: str | None = None
    ollama_model: str | None = None
    fast_mode: dict[str, Any] | None = None
    deep_mode: dict[str, Any] | None = None
    default_market: str | None = None
    default_timeframe: str | None = None
    theme: str | None = None
    notifications: dict[str, Any] | None = None
    risk: dict[str, Any] | None = None
    paper_account: dict[str, Any] | None = None
    provider_api_keys: dict[str, str] | None = None


class StrategyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9-]+$")
    description: str = ""
    category: str = "technical"
    parameters: dict[str, Any] = Field(default_factory=dict)
    entry_rules: dict[str, Any] = Field(default_factory=dict)
    exit_rules: dict[str, Any] = Field(default_factory=dict)
    risk_config: dict[str, Any] = Field(default_factory=dict)


class HaltRequest(BaseModel):
    halted: bool
    reason: str = Field(default="", max_length=500)


class SignalTradeRequest(BaseModel):
    quantity: float | None = Field(default=None, gt=0)
    confirm_simulation: bool = True
