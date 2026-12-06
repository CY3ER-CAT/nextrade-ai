from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.market_data.yahoo import MarketFrame, Quote
from app.models.entities import Instrument
from app.risk.engine import RiskDecision
from app.signals.validator import ValidationOutcome
from app.strategies.engine import StrategyCandidate


@dataclass(slots=True)
class AnalysisContext:
    session: AsyncSession
    instrument: Instrument
    timeframe: str
    frame: MarketFrame
    quote: Quote | None = None
    analysis: dict[str, Any] = field(default_factory=dict)
    patterns: dict[str, Any] = field(default_factory=dict)
    news: list[dict[str, Any]] = field(default_factory=list)
    sentiment: dict[str, Any] = field(default_factory=dict)
    candidates: list[StrategyCandidate] = field(default_factory=list)
    validation: ValidationOutcome | None = None
    risk: RiskDecision | None = None
    extras: dict[str, Any] = field(default_factory=dict)
    signal_id: int | None = None
    deep: bool = True
