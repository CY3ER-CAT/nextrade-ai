from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Timeframe = Literal["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1wk"]


class AskRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class AnalyzeRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    timeframe: Timeframe = "1d"
    deep: bool = True


class WatchlistRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)


class OrderRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    side: Literal["BUY", "SELL"]
    quantity: float = Field(gt=0, allow_inf_nan=False)
    order_type: Literal["MARKET", "LIMIT"] = "MARKET"
    limit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    stop_loss: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    take_profit: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    strategy: str = Field(default="manual", max_length=120)
    confirm_simulation: bool = True

    @model_validator(mode="after")
    def limit_orders_need_a_price(self) -> "OrderRequest":
        if self.order_type == "LIMIT" and self.limit_price is None:
            raise ValueError("limit_price is required for a LIMIT order")
        return self


class ClosePositionRequest(BaseModel):
    confirm_simulation: bool = True


class BacktestRequest(BaseModel):
    strategy_slug: str
    symbol: str
    timeframe: Timeframe = "1d"
    initial_capital: float = Field(default=100000, gt=0, allow_inf_nan=False)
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


class ModelProfileUpdate(BaseModel):
    """Any subset of a profile; an explicit null is refused, not stored."""

    think: bool = False
    num_predict: int = Field(default=128, ge=16, le=4096)
    temperature: float = Field(default=0.1, ge=0, le=2)
    timeout_s: float = Field(default=12, ge=1, le=600)


class PaperAccountUpdate(BaseModel):
    initial_balance: float = Field(default=100000, gt=0, allow_inf_nan=False)
    fee_bps: float = Field(default=5, ge=0, le=200)
    slippage_bps: float = Field(default=2, ge=0, le=200)


class SettingsUpdate(BaseModel):
    ollama_endpoint: str | None = Field(default=None, max_length=300, pattern=r"^https?://[^\s]+$")
    ollama_model: str | None = Field(default=None, min_length=1, max_length=80)
    fast_mode: ModelProfileUpdate | None = None
    deep_mode: ModelProfileUpdate | None = None
    default_market: str | None = Field(default=None, max_length=40)
    default_timeframe: Timeframe | None = None
    theme: str | None = Field(default=None, max_length=40)
    notifications: dict[str, bool] | None = None
    risk: RiskLimitUpdate | None = None
    paper_account: PaperAccountUpdate | None = None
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
    quantity: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    confirm_simulation: bool = True
