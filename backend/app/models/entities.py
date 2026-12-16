from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.types import TypeDecorator
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Timestamps are UTC going in and coming out.

    SQLite drops the timezone, so plain columns came back naive and the browser
    showed them as local time.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None or value.tzinfo:
            return value
        return value.replace(tzinfo=timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="Local Trader")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Setting(Base):
    __tablename__ = "settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    value: Mapped[Any] = mapped_column(JSON)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    asset_class: Mapped[str] = mapped_column(String(32), index=True)
    exchange: Mapped[str] = mapped_column(String(64), default="")
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    provider: Mapped[str] = mapped_column(String(32), default="yahoo")
    provider_symbol: Mapped[str] = mapped_column(String(32))
    sector: Mapped[str] = mapped_column(String(80), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    candles: Mapped[list["Candle"]] = relationship(back_populates="instrument")


class MarketProvider(Base):
    __tablename__ = "market_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(32), default="market_data")
    status: Mapped[str] = mapped_column(String(20), default="unknown")
    last_checked: Mapped[datetime | None] = mapped_column(UTCDateTime)
    notes: Mapped[str] = mapped_column(Text, default="")


class Candle(Base):
    __tablename__ = "candles"
    __table_args__ = (
        UniqueConstraint("instrument_id", "timeframe", "timestamp", name="uq_candle"),
        Index("ix_candles_lookup", "instrument_id", "timeframe", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    timeframe: Mapped[str] = mapped_column(String(8), index=True)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(32), default="yahoo")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)

    instrument: Mapped["Instrument"] = relationship(back_populates="candles")


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"
    __table_args__ = (Index("ix_snapshot_instrument_time", "instrument_id", "captured_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    price: Mapped[float] = mapped_column(Float)
    change: Mapped[float] = mapped_column(Float, default=0)
    change_pct: Mapped[float] = mapped_column(Float, default=0)
    volume: Mapped[float] = mapped_column(Float, default=0)
    source: Mapped[str] = mapped_column(String(40), default="yahoo")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    freshness_seconds: Mapped[int] = mapped_column(Integer, default=0)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Watchlist(Base):
    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("user_id", "instrument_id", name="uq_watchlist"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    instrument: Mapped["Instrument"] = relationship()


class NewsItem(Base):
    __tablename__ = "news"
    __table_args__ = (Index("ix_news_published", "published_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True
    )
    headline: Mapped[str] = mapped_column(String(500), index=True)
    url: Mapped[str] = mapped_column(String(1000), default="")
    source: Mapped[str] = mapped_column(String(120), default="")
    published_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    relevance: Mapped[float] = mapped_column(Float, default=0)
    sentiment: Mapped[str] = mapped_column(String(16), default="neutral")
    sentiment_score: Mapped[float] = mapped_column(Float, default=0)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    instrument: Mapped["Instrument | None"] = relationship()


class SentimentSnapshot(Base):
    __tablename__ = "sentiment_snapshots"
    __table_args__ = (Index("ix_sentiment_instrument_time", "instrument_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True
    )
    positive: Mapped[float] = mapped_column(Float, default=0)
    negative: Mapped[float] = mapped_column(Float, default=0)
    neutral: Mapped[float] = mapped_column(Float, default=0)
    score: Mapped[float] = mapped_column(Float, default=0)
    sample_size: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(80), default="news-lexicon")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class IndicatorResult(Base):
    __tablename__ = "indicator_results"
    __table_args__ = (Index("ix_indicator_instrument_time", "instrument_id", "calculated_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    timeframe: Mapped[str] = mapped_column(String(8))
    name: Mapped[str] = mapped_column(String(64))
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    signal: Mapped[str] = mapped_column(String(24), default="neutral")
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    calculated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PatternResult(Base):
    __tablename__ = "pattern_results"
    __table_args__ = (Index("ix_pattern_instrument_time", "instrument_id", "detected_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    timeframe: Mapped[str] = mapped_column(String(8))
    pattern_type: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(80))
    direction: Mapped[str] = mapped_column(String(16), default="neutral")
    confidence: Mapped[float] = mapped_column(Float, default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Strategy(Base):
    __tablename__ = "strategies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(64), default="technical")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    versions: Mapped[list["StrategyVersion"]] = relationship(back_populates="strategy")


class StrategyVersion(Base):
    __tablename__ = "strategy_versions"
    __table_args__ = (UniqueConstraint("strategy_id", "version", name="uq_strategy_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_id: Mapped[int] = mapped_column(ForeignKey("strategies.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    entry_rules: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    exit_rules: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    risk_config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    strategy: Mapped["Strategy"] = relationship(back_populates="versions")


class Signal(Base):
    __tablename__ = "signals"
    __table_args__ = (Index("ix_signal_created", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    strategy_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("strategy_versions.id", ondelete="SET NULL"), nullable=True
    )
    direction: Mapped[str] = mapped_column(String(8), default="HOLD")
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")
    entry_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_reward: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0)
    rationale: Mapped[str] = mapped_column(Text, default="")
    indicators: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    patterns: Mapped[list[Any]] = mapped_column(JSON, default=list)
    news_context: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(24), default="inconclusive", index=True)
    data_timestamp: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)

    instrument: Mapped["Instrument"] = relationship()
    strategy_version: Mapped["StrategyVersion | None"] = relationship()
    validations: Mapped[list["SignalValidation"]] = relationship(
        back_populates="signal", cascade="all, delete-orphan"
    )


class SignalValidation(Base):
    __tablename__ = "signal_validations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("signals.id", ondelete="CASCADE"))
    validator: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(24))
    score: Mapped[float] = mapped_column(Float, default=0)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    signal: Mapped["Signal"] = relationship(back_populates="validations")


class RiskEvaluation(Base):
    __tablename__ = "risk_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signal_id: Mapped[int | None] = mapped_column(
        ForeignKey("signals.id", ondelete="SET NULL"), nullable=True
    )
    order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    approved: Mapped[bool] = mapped_column(Boolean, default=False)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    position_size: Mapped[float] = mapped_column(Float, default=0)
    risk_amount: Mapped[float] = mapped_column(Float, default=0)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Portfolio(Base):
    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100), default="Paper Portfolio")
    initial_balance: Mapped[float] = mapped_column(Float, default=100000)
    cash: Mapped[float] = mapped_column(Float, default=100000)
    equity: Mapped[float] = mapped_column(Float, default=100000)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0)
    unrealized_pnl: Mapped[float] = mapped_column(Float, default=0)
    day_pnl: Mapped[float] = mapped_column(Float, default=0)
    # Equity at the start of the current UTC day; day_pnl is measured from it.
    day_start_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    day_start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Highest equity ever marked; NULL until the first mark after upgrading.
    peak_equity: Mapped[float | None] = mapped_column(Float, nullable=True)
    halted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )

    positions: Mapped[list["Position"]] = relationship(back_populates="portfolio")


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (Index("ix_position_portfolio_status", "portfolio_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String(8), default="LONG")
    quantity: Mapped[float] = mapped_column(Float, default=0)
    avg_entry: Mapped[float] = mapped_column(Float, default=0)
    current_price: Mapped[float] = mapped_column(Float, default=0)
    market_value: Mapped[float] = mapped_column(Float, default=0)
    unrealized_pnl: Mapped[float] = mapped_column(Float, default=0)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="OPEN")
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )

    portfolio: Mapped["Portfolio"] = relationship(back_populates="positions")
    instrument: Mapped["Instrument"] = relationship()


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_order_portfolio_status", "portfolio_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String(8))
    order_type: Mapped[str] = mapped_column(String(16), default="MARKET")
    quantity: Mapped[float] = mapped_column(Float)
    limit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    fees: Mapped[float] = mapped_column(Float, default=0)
    slippage: Mapped[float] = mapped_column(Float, default=0)
    reason: Mapped[str] = mapped_column(Text, default="")
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)
    # Timeframe of the signal behind the order; NULL for manual orders.
    timeframe: Mapped[str | None] = mapped_column(String(8), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    filled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    instrument: Mapped["Instrument"] = relationship()
    portfolio: Mapped["Portfolio"] = relationship()


class Execution(Base):
    __tablename__ = "executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    price: Mapped[float] = mapped_column(Float)
    quantity: Mapped[float] = mapped_column(Float)
    fees: Mapped[float] = mapped_column(Float, default=0)
    slippage: Mapped[float] = mapped_column(Float, default=0)
    executed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Trade(Base):
    __tablename__ = "trades"
    __table_args__ = (Index("ix_trade_closed", "closed_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String(8), default="LONG")
    quantity: Mapped[float] = mapped_column(Float)
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float] = mapped_column(Float)
    pnl: Mapped[float] = mapped_column(Float, default=0)
    fees: Mapped[float] = mapped_column(Float, default=0)
    opened_at: Mapped[datetime] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    strategy: Mapped[str] = mapped_column(String(120), default="")
    # Timeframe of the signal that opened the trade. NULL for trades recorded
    # before this column existed.
    timeframe: Mapped[str | None] = mapped_column(String(8), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True)


class BacktestRun(Base):
    __tablename__ = "backtest_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("strategy_versions.id", ondelete="SET NULL"), nullable=True
    )
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")
    start_date: Mapped[datetime | None] = mapped_column(UTCDateTime)
    end_date: Mapped[datetime | None] = mapped_column(UTCDateTime)
    initial_capital: Mapped[float] = mapped_column(Float, default=100000)
    fees_bps: Mapped[float] = mapped_column(Float, default=5)
    slippage_bps: Mapped[float] = mapped_column(Float, default=2)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    trades: Mapped[list["BacktestTrade"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class BacktestTrade(Base):
    __tablename__ = "backtest_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("backtest_runs.id", ondelete="CASCADE"))
    side: Mapped[str] = mapped_column(String(8), default="LONG")
    entry_time: Mapped[datetime] = mapped_column(UTCDateTime)
    exit_time: Mapped[datetime] = mapped_column(UTCDateTime)
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float] = mapped_column(Float)
    quantity: Mapped[float] = mapped_column(Float)
    pnl: Mapped[float] = mapped_column(Float, default=0)
    fees: Mapped[float] = mapped_column(Float, default=0)
    reason: Mapped[str] = mapped_column(String(80), default="")

    run: Mapped["BacktestRun"] = relationship(back_populates="trades")


class AgentDefinition(Base):
    __tablename__ = "agent_definitions"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    role: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(8), default="FAST")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    tasks: Mapped[list["AgentTask"]] = relationship(back_populates="agent")


class AgentTask(Base):
    __tablename__ = "agent_tasks"
    __table_args__ = (Index("ix_agent_task_status", "status", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_definitions.id", ondelete="CASCADE"))
    task_type: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(16), default="QUEUED")
    input_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    output_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    parent_task_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    agent: Mapped["AgentDefinition"] = relationship(back_populates="tasks")


class AgentLog(Base):
    __tablename__ = "agent_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent_definitions.id", ondelete="CASCADE"))
    task_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"), nullable=True
    )
    level: Mapped[str] = mapped_column(String(12), default="INFO")
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class InferenceLog(Base):
    __tablename__ = "inference_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    mode: Mapped[str] = mapped_column(String(8), index=True)
    model: Mapped[str] = mapped_column(String(80))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    thinking_chars: Mapped[int] = mapped_column(Integer, default=0)
    content_chars: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    ttft_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="OK")
    done_reason: Mapped[str] = mapped_column(String(24), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SystemAlert(Base):
    __tablename__ = "system_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    severity: Mapped[str] = mapped_column(String(16), default="info")
    source: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuditRecord(Base):
    __tablename__ = "audit_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(80), default="local")
    action: Mapped[str] = mapped_column(String(120))
    entity: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"
    __table_args__ = (Index("ix_portfolio_snapshot_time", "portfolio_id", "captured_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    equity: Mapped[float] = mapped_column(Float, default=0)
    cash: Mapped[float] = mapped_column(Float, default=0)
    invested: Mapped[float] = mapped_column(Float, default=0)
    unrealized_pnl: Mapped[float] = mapped_column(Float, default=0)
    realized_pnl: Mapped[float] = mapped_column(Float, default=0)
    captured_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class JudgeDecision(Base):
    """Master Trade Judge decisions for each trading signal."""
    __tablename__ = "judge_decisions"
    __table_args__ = (
        Index("ix_judge_decision_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"), nullable=True
    )
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"), nullable=True
    )
    strategy_slug: Mapped[str] = mapped_column(String(120), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")

    # Judge decision
    decision: Mapped[str] = mapped_column(
        String(24),
        default="WAITING",
    )  # APPROVED | REJECTED | WAITING | RE_EVALUATE | BLOCKED_BY_RISK
    decision_timestamp: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow
    )

    # Reasons and evidence
    reason: Mapped[str] = mapped_column(Text, default="")
    historical_failure_match: Mapped[bool] = mapped_column(Boolean, default=False)
    failure_pattern_id: Mapped[int | None] = mapped_column(
        ForeignKey("judge_failure_patterns.id", ondelete="SET NULL"), nullable=True
    )
    strategy_health: Mapped[str] = mapped_column(
        String(32), default="HEALTHY"
    )  # HEALTHY | CAUTION | UNDERPERFORMING | SUSPENDED | INSUFFICIENT_DATA

    supporting_evidence: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )
    contradicting_evidence: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    recommended_action: Mapped[str] = mapped_column(
        String(32), default="WAIT"
    )  # WAIT | APPROVE | REJECT | REEVALUATE
    requires_risk_validation: Mapped[bool] = mapped_column(
        Boolean, default=True
    )

    # Agent information
    agent_outputs_summary: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )
    agent_disagreements: Mapped[bool] = mapped_column(Boolean, default=False)

    # Risk integration
    risk_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    risk_evaluation_id: Mapped[int | None] = mapped_column(
        ForeignKey("risk_evaluations.id", ondelete="SET NULL"), nullable=True
    )

    # Persistence
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow
    )


class JudgeFailurePattern(Base):
    """Historical failure-pattern database for repeated losing signal protection."""
    __tablename__ = "judge_failure_patterns"
    __table_args__ = (
        Index("ix_failure_pattern_strategy", "strategy_slug"),
        Index("ix_failure_pattern_match_score", "match_score"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_slug: Mapped[str] = mapped_column(String(120), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")
    min_sample_size: Mapped[int] = mapped_column(Integer, default=5)
    failure_threshold: Mapped[float] = mapped_column(
        Float, default=0.6
    )  # proportion of failures to trigger suspension

    # Pattern characteristics
    pattern_name: Mapped[str] = mapped_column(String(120), default="")
    associated_indicators: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )
    associated_patterns: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )
    associated_volatility_range: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )
    associated_volume_condition: Mapped[str] = mapped_column(
        String(32), default="normal"
    )
    associated_market_context: Mapped[str] = mapped_column(
        String(120), default=""
    )
    associated_news_sentiment: Mapped[str] = mapped_column(
        String(16), default="neutral"
    )

    # Performance metrics
    total_occurrences: Mapped[int] = mapped_column(Integer, default=0)
    total_failures: Mapped[int] = mapped_column(Integer, default=0)
    failure_rate: Mapped[float] = mapped_column(Float, default=0.0)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_triggered_at: Mapped[datetime | None] = mapped_column(
        UTCDateTime, nullable=True
    )
    suspension_status: Mapped[str] = mapped_column(
        String(32), default="ACTIVE"
    )  # ACTIVE | SUSPENDED | CAUTION
    match_score: Mapped[float] = mapped_column(Float, default=0.0)

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )


class JudgeStrategyHealth(Base):
    """Performance records for every strategy."""
    __tablename__ = "judge_strategy_health"
    __table_args__ = (
        Index("ix_strategy_health_slug", "strategy_slug"),
        Index("ix_strategy_health_last_updated", "last_updated_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_slug: Mapped[str] = mapped_column(
        String(120), unique=True, index=True
    )
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")

    # Trade counts
    total_trades: Mapped[int] = mapped_column(Integer, default=0)
    winning_trades: Mapped[int] = mapped_column(Integer, default=0)
    losing_trades: Mapped[int] = mapped_column(Integer, default=0)

    # Performance metrics
    win_rate: Mapped[float] = mapped_column(Float, default=0.0)
    profit_factor: Mapped[float] = mapped_column(Float, default=0.0)
    expectancy: Mapped[float] = mapped_column(Float, default=0.0)
    max_drawdown: Mapped[float] = mapped_column(Float, default=0.0)
    consecutive_losses: Mapped[int] = mapped_column(Integer, default=0)
    current_drawdown: Mapped[float] = mapped_column(Float, default=0.0)

    # Recent performance (last N trades)
    recent_trades: Mapped[int] = mapped_column(Integer, default=0)
    recent_win_rate: Mapped[float] = mapped_column(Float, default=0.0)
    recent_trade_count: Mapped[int] = mapped_column(Integer, default=0)

    # Performance by instrument
    performance_by_instrument: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )

    # Performance by market condition
    performance_by_condition: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )

    # Health classification
    health_classification: Mapped[str] = mapped_column(
        String(32), default="HEALTHY"
    )

    # Timestamps
    last_updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, onupdate=utcnow
    )
    last_calculated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow
    )


class JudgeLearningRecord(Base):
    """Learning engine records - every completed trade + analysis."""
    __tablename__ = "judge_learning_records"
    __table_args__ = (
        Index("ix_learning_record_created", "created_at"),
        Index("ix_learning_record_strategy", "strategy_slug"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    signal_id: Mapped[int] = mapped_column(
        ForeignKey("signals.id", ondelete="CASCADE"), nullable=True
    )
    trade_id: Mapped[int] = mapped_column(
        ForeignKey("trades.id", ondelete="SET NULL"), nullable=True
    )

    # Trade details
    direction: Mapped[str] = mapped_column(String(8), default="LONG")
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float] = mapped_column(Float)
    pnl: Mapped[float] = mapped_column(Float, default=0)
    fees: Mapped[float] = mapped_column(Float, default=0)
    slippage: Mapped[float] = mapped_column(Float, default=0)

    # Strategy and context
    strategy_slug: Mapped[str] = mapped_column(String(120), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")
    instrument_symbol: Mapped[str] = mapped_column(String(32), nullable=True)

    # Judge decision
    judge_decision: Mapped[str] = mapped_column(
        String(24), default="WAITING"
    )
    judge_reason: Mapped[str] = mapped_column(Text, default="")

    # Loss analysis classification
    loss_classification: Mapped[str] = mapped_column(
        String(32), default="other"
    )  # 13 classifications from the spec

    # Risk evaluation
    risk_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)

    # Learning insights
    identified_issues: Mapped[list[str]] = mapped_column(
        JSON, default=list
    )
    improvement_hypotheses: Mapped[list[str]] = mapped_column(
        JSON, default=list
    )

    # Persistence
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow
    )


class TradeLossAnalysis(Base):
    """Post-trade loss analysis with 13 classifications."""
    __tablename__ = "trade_loss_analyses"
    __table_args__ = (
        Index("ix_loss_analysis_trade", "trade_id"),
        Index("ix_loss_analysis_classification", "loss_classification"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trade_id: Mapped[int] = mapped_column(
        ForeignKey("trades.id", ondelete="CASCADE"), unique=True
    )

    # Full trade details
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float] = mapped_column(Float)
    direction: Mapped[str] = mapped_column(String(8), default="LONG")
    realized_pnl: Mapped[float] = mapped_column(Float, default=0)

    # Strategy and timeframe
    strategy_slug: Mapped[str] = mapped_column(String(120), nullable=True)
    timeframe: Mapped[str] = mapped_column(String(8), default="1d")

    # Entry and exit indicators
    entry_indicators: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )
    exit_indicators: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict
    )

    # Candlestick and chart patterns
    entry_candlestick_pattern: Mapped[str] = mapped_column(
        String(64), default=""
    )
    exit_candlestick_pattern: Mapped[str] = mapped_column(
        String(64), default=""
    )
    entry_chart_pattern: Mapped[str] = mapped_column(String(80), default="")
    exit_chart_pattern: Mapped[str] = mapped_column(String(80), default="")

    # Volume and trend conditions
    volume_condition: Mapped[str] = mapped_column(String(32), default="normal")
    trend_condition: Mapped[str] = mapped_column(String(32), default="sideways")
    volatility_at_entry: Mapped[float] = mapped_column(Float, default=0.0)
    market_session: Mapped[str] = mapped_column(String(32), default="")

    # News context
    news_headline: Mapped[str] = mapped_column(String(500), default="")
    news_sentiment: Mapped[str] = mapped_column(String(16), default="neutral")

    # Judge and risk
    judge_decision: Mapped[str] = mapped_column(String(24), default="")
    judge_reason_summary: Mapped[str] = mapped_column(String(500), default="")
    risk_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    risk_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)

    # Loss classification (1-13 from the spec)
    loss_classification: Mapped[str] = mapped_column(
        String(32), default="other"
    )

    # Confidence in classification
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.0)

    # Persistence
    analyzed_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow
    )


class BinarySignal(Base):
    """A CALL/PUT signal with an expiry, and its measured outcome.

    ``shadow`` signals are recorded and resolved exactly like live ones but are
    not shown as actionable or alerted (suspended strategies, AI vetoes), so
    the system keeps learning whether they would have worked.
    """

    __tablename__ = "binary_signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(24), index=True)
    timeframe: Mapped[str] = mapped_column(String(8), index=True)
    expiry_minutes: Mapped[int] = mapped_column(Integer)
    direction: Mapped[str] = mapped_column(String(4))  # CALL | PUT
    strategy: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[float] = mapped_column(Float)
    regime: Mapped[str] = mapped_column(String(16), default="")
    entry_price: Mapped[float] = mapped_column(Float)
    entry_time: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    expiry_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    status: Mapped[str] = mapped_column(String(8), default="OPEN", index=True)  # OPEN|WIN|LOSS|TIE|VOID
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    shadow: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    shadow_reason: Mapped[str] = mapped_column(String(160), default="")
    ai_decision: Mapped[str] = mapped_column(String(16), default="")
    ai_reason: Mapped[str] = mapped_column(Text, default="")
    payout_pct: Mapped[float] = mapped_column(Float, default=85.0)
    features: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
