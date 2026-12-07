"""Regression tests for the Master Trade Judge repair findings (F1-F14).

Each test encodes the *correct* behaviour, so on the unrepaired baseline it fails.
Tests touch only temporary SQLite databases; the real ``data/nextrade.db`` is never used.
"""

from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.database.base import Base
from app.models.entities import (
    Instrument,
    JudgeDecision,
    JudgeLearningRecord,
    JudgeStrategyHealth,
    Trade,
    TradeLossAnalysis,
)
from app.services import judge_service as judge_module
from app.services.judge_service import MasterTradeJudge


@pytest_asyncio.fixture
async def session(tmp_path) -> AsyncIterator[AsyncSession]:
    """A fresh, fully isolated SQLite database for each test."""
    url = f"sqlite+aiosqlite:///{(tmp_path / 'judge.db').as_posix()}"
    engine = create_async_engine(url, poolclass=NullPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        yield db
    await engine.dispose()


async def _instrument(session: AsyncSession, symbol: str = "AAPL") -> Instrument:
    instrument = Instrument(
        symbol=symbol,
        name=f"{symbol} Inc.",
        asset_class="equity",
        provider_symbol=symbol,
    )
    session.add(instrument)
    await session.flush()
    return instrument


async def _trade(
    session: AsyncSession,
    instrument: Instrument,
    *,
    pnl: float,
    strategy: str = "ema-crossover",
    closed_at: datetime | None = None,
) -> Trade:
    trade = Trade(
        portfolio_id=1,
        instrument_id=instrument.id,
        side="LONG",
        quantity=1.0,
        entry_price=100.0,
        exit_price=100.0 + pnl,
        pnl=pnl,
        opened_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        closed_at=closed_at or datetime(2025, 1, 2, tzinfo=timezone.utc),
        strategy=strategy,
        is_simulated=True,
    )
    session.add(trade)
    await session.flush()
    return trade


# ── F1 + F10: real risk-engine gate, no phantom stop_loss attribute ────────────


@pytest.mark.asyncio
async def test_f1_risk_gate_does_not_read_missing_stop_loss(session: AsyncSession) -> None:
    instrument = await _instrument(session)
    judge = MasterTradeJudge(session)
    decision = JudgeDecision(
        decision="APPROVED",
        recommended_action="APPROVE",
        confidence=0.9,
        reason="ok",
    )
    # A valid long setup must reach, and pass, the real risk engine without crashing.
    risk = await judge._submit_to_risk_engine(
        decision,
        instrument,
        direction="BUY",
        entry_price=100.0,
        quantity=None,
        stop_loss=95.0,
        take_profit=110.0,
    )
    assert risk.approved is True, risk.reasons
    assert risk.checks, "real risk engine must populate checks"


@pytest.mark.asyncio
async def test_f10_risk_gate_uses_real_engine_and_can_reject(session: AsyncSession) -> None:
    instrument = await _instrument(session)
    judge = MasterTradeJudge(session)
    decision = JudgeDecision(
        decision="APPROVED",
        recommended_action="APPROVE",
        confidence=0.9,
        reason="ok",
    )
    # Stop above entry for a long is invalid; the old stub approved this.
    risk = await judge._submit_to_risk_engine(
        decision,
        instrument,
        direction="BUY",
        entry_price=100.0,
        quantity=None,
        stop_loss=150.0,
        take_profit=200.0,
    )
    assert risk.approved is False
    assert risk.reasons
    assert risk.checks


@pytest.mark.asyncio
async def test_f10_judge_rejection_is_never_upgraded_by_risk(session: AsyncSession) -> None:
    instrument = await _instrument(session)
    judge = MasterTradeJudge(session)
    decision = JudgeDecision(
        decision="REJECTED",
        recommended_action="REJECT",
        confidence=0.9,
        reason="bad setup",
    )
    risk = await judge._submit_to_risk_engine(
        decision,
        instrument,
        direction="BUY",
        entry_price=100.0,
        quantity=None,
        stop_loss=95.0,
        take_profit=110.0,
    )
    assert risk.approved is False


# ── F2: every decision is inserted, never overwritten through NULL signal_id ───


@pytest.mark.asyncio
async def test_f2_record_decision_inserts_each_decision(session: AsyncSession) -> None:
    judge = MasterTradeJudge(session)
    first = JudgeDecision(decision="WAITING", reason="first")
    second = JudgeDecision(decision="REJECTED", reason="second")
    await judge._record_decision(first)
    await judge._record_decision(second)
    count = await session.scalar(select(func.count()).select_from(JudgeDecision))
    assert count == 2


# ── F3: valid decision/action vocabularies live in one place ───────────────────


def test_f3_valid_vocabularies_are_defined_once() -> None:
    assert hasattr(judge_module, "VALID_DECISION_STATES")
    assert hasattr(judge_module, "VALID_RECOMMENDED_ACTIONS")
    assert len(judge_module.VALID_DECISION_STATES) == 5
    assert "WAIT" not in judge_module.VALID_DECISION_STATES
    # Every fallback action must be a member of the canonical action set.
    assert set(judge_module.VALID_RECOMMENDED_ACTIONS) <= {
        "APPROVE",
        "REJECT",
        "WAIT",
        "REEVALUATE",
        "BLOCK",
    }


# ── F4: malformed/incomplete LLM JSON fails closed, never approves ─────────────


def test_f4_incomplete_judge_json_never_approves() -> None:
    judge = MasterTradeJudge(None)  # parsing does not touch the DB
    result = judge._parse_judge_json('{"decision": "APPROVED"}')
    assert result["decision"] != "APPROVED"
    assert result.get("parse_error") is True


def test_f4_invalid_json_fails_closed() -> None:
    judge = MasterTradeJudge(None)
    result = judge._parse_judge_json("not json at all")
    assert result["decision"] in {"WAITING", "REJECTED"}
    assert result.get("parse_error") is True


def test_f4_confidence_out_of_range_is_rejected() -> None:
    judge = MasterTradeJudge(None)
    payload = (
        '{"decision": "APPROVED", "reason": "x", "confidence": 42,'
        ' "supporting_evidence": [], "contradicting_evidence": []}'
    )
    result = judge._parse_judge_json(payload)
    assert result["decision"] != "APPROVED"


# ── F5: all 13 loss categories are declared and used ──────────────────────────


def test_f5_thirteen_loss_categories_exist() -> None:
    assert hasattr(judge_module, "LOSS_CLASSIFICATIONS")
    assert len(judge_module.LOSS_CLASSIFICATIONS) == 13


def test_f5_classify_loss_returns_declared_category() -> None:
    category = MasterTradeJudge._classify_loss(
        pnl=-10.0, entry_price=100.0, exit_price=90.0, direction="LONG", strategy_slug="x"
    )
    assert category in judge_module.LOSS_CLASSIFICATIONS


# ── F6: conflict detection understands the real vocabularies ──────────────────


@pytest.mark.asyncio
async def test_f6_aligned_sentiment_and_trend_do_not_conflict(session: AsyncSession) -> None:
    judge = MasterTradeJudge(session)
    agent_outputs = {"A01": {"signal": {"direction": "BUY"}}}
    result = await judge._identify_conflicts(
        agent_outputs,
        indicators_analysis={"rsi": 75.0},
        trend_volume={"trend": "strong"},
        news_analysis={"sentiment_label": "bullish"},
    )
    assert "news_sentiment_contradicts_agent_direction" not in result["conflicts"]
    assert "rsi_overbearish_despite_trend" not in result["conflicts"]


@pytest.mark.asyncio
async def test_f6_opposing_sentiment_is_a_conflict(session: AsyncSession) -> None:
    judge = MasterTradeJudge(session)
    result = await judge._identify_conflicts(
        {"A01": {"signal": {"direction": "BUY"}}},
        indicators_analysis={"rsi": 50.0},
        trend_volume={"trend": "sideways"},
        news_analysis={"sentiment_label": "bearish"},
    )
    assert "news_sentiment_contradicts_agent_direction" in result["conflicts"]


# ── F7: drawdown is peak-to-trough on a chronological equity curve ────────────


@pytest.mark.asyncio
async def test_f7_max_drawdown_uses_equity_curve(session: AsyncSession) -> None:
    instrument = await _instrument(session)
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    for offset, pnl in enumerate([5.0, 5.0, -10.0]):
        await _trade(
            session, instrument, pnl=pnl, closed_at=start + timedelta(days=offset)
        )
    stats = await MasterTradeJudge(session)._calculate_strategy_stats(
        "ema-crossover", instrument.id
    )
    # Cumulative [5, 10, 0] → peak 10, trough 0 → drawdown 10 (not max-min = 15).
    assert stats["max_drawdown"] == pytest.approx(10.0)


# ── F8: historical queries respect strategy/timeframe and expose timeframe ────


@pytest.mark.asyncio
async def test_f8_historical_trades_filter_by_strategy(session: AsyncSession) -> None:
    instrument = await _instrument(session)
    await _trade(session, instrument, pnl=10.0, strategy="ema-crossover")
    await _trade(session, instrument, pnl=-10.0, strategy="rsi-reversal")
    trades = await MasterTradeJudge(session)._get_historical_trades(
        instrument.id, "ema-crossover", "1d"
    )
    assert trades
    assert all(t["strategy"] == "ema-crossover" for t in trades)
    assert all("timeframe" in t for t in trades)


# ── F9: reading strategy health has no write side effect ──────────────────────


@pytest.mark.asyncio
async def test_f9_health_lookup_is_read_only(session: AsyncSession) -> None:
    judge = MasterTradeJudge(session)
    health = await judge._get_strategy_health("does-not-exist")
    assert health.strategy_slug == "does-not-exist"
    assert len(session.new) == 0, "a read must not stage an INSERT"


# ── F11: no duplicate imports ─────────────────────────────────────────────────


def test_f11_no_duplicate_imports() -> None:
    import ast

    source = inspect.getsource(judge_module)
    tree = ast.parse(source)
    imported: list[tuple[str | None, str]] = []
    # Only module-level imports count; deliberate function-local imports are fine.
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.append((node.module, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported.append((alias.name, ""))
    duplicates = {item for item in imported if imported.count(item) > 1}
    assert not duplicates, f"duplicate imports: {duplicates}"


# ── F12: closing a losing trade writes a learning record + health update ──────


@pytest.mark.asyncio
async def test_f12_loss_analysis_updates_learning_and_health(session: AsyncSession) -> None:
    instrument = await _instrument(session)
    trade = await _trade(session, instrument, pnl=-10.0, strategy="ema-crossover")
    judge = MasterTradeJudge(session)
    await judge.record_trade_loss_analysis(
        trade_id=trade.id,
        direction="LONG",
        entry_price=100.0,
        exit_price=90.0,
        pnl=-10.0,
        strategy_slug="ema-crossover",
    )
    learning = await session.scalar(select(JudgeLearningRecord))
    assert learning is not None
    assert learning.trade_id == trade.id
    assert learning.loss_classification in judge_module.LOSS_CLASSIFICATIONS
    health = await session.scalar(
        select(JudgeStrategyHealth).where(
            JudgeStrategyHealth.strategy_slug == "ema-crossover"
        )
    )
    assert health is not None
    assert health.total_trades == 1
    assert health.losing_trades == 1
    analysis = await session.scalar(select(TradeLossAnalysis))
    assert analysis is not None


# ── F13: /judge/analyze must not fabricate agent/market/news inputs ────────────


def test_f13_analyze_route_has_no_fabricated_inputs() -> None:
    from app.api import judge_routes

    source = inspect.getsource(judge_routes.analyze_signal)
    assert "Mock agent outputs" not in source
    assert "Mock market data" not in source
    assert "Mock news sentiment" not in source


def test_f14_signal_order_path_invokes_judge() -> None:
    from app.api import agent_routes

    source = inspect.getsource(agent_routes.paper_trade_signal)
    assert "judge" in source.lower()
    assert "MasterTradeJudge" in source or "judge_signal" in source.lower()


def test_f14_manual_order_path_invokes_judge() -> None:
    from app.api import trading_routes

    source = inspect.getsource(trading_routes.create_order)
    assert "judge" in source.lower()


def test_f14_signal_endpoint_blocks_when_judge_rejects(client, monkeypatch) -> None:
    """Functional proof: a Judge rejection stops the signal→order path."""
    import asyncio
    from types import SimpleNamespace

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.api import agent_routes
    from app.core.config import settings
    from app.models.entities import Instrument, Signal
    from app.services.judge_service import MasterTradeJudge

    async def _setup() -> int:
        engine = create_async_engine(settings.database_url, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        async with maker() as session:
            instrument = await session.scalar(
                select(Instrument).where(Instrument.symbol == "AAPL")
            )
            signal = Signal(
                instrument_id=instrument.id,
                direction="BUY",
                timeframe="1d",
                entry_price=100.0,
                stop_loss=95.0,
                take_profit=110.0,
                confidence=0.8,
                status="approved",
            )
            session.add(signal)
            await session.commit()
            signal_id = signal.id
        await engine.dispose()
        return signal_id

    signal_id = asyncio.run(_setup())

    async def fake_quote(_instrument):
        return SimpleNamespace(is_demo=False, price=100.0)

    async def fake_evaluate_order(self, **kwargs):
        return SimpleNamespace(
            decision="REJECTED",
            risk_approved=False,
            reason="Judge says no",
            risk_reasons=["Judge says no"],
        )

    monkeypatch.setattr(agent_routes.market_data, "quote", fake_quote)
    monkeypatch.setattr(MasterTradeJudge, "evaluate_order", fake_evaluate_order)

    response = client.post(
        f"/api/v1/signals/{signal_id}/paper-trade",
        json={"quantity": 1, "confirm_simulation": True},
    )
    assert response.status_code == 409
    assert "Judge" in response.text


# ── LLM authority: explanation only, never approval ───────────────────────────


@pytest.mark.asyncio
async def test_llm_cannot_upgrade_a_deterministic_rejection(
    session: AsyncSession, monkeypatch
) -> None:
    from types import SimpleNamespace

    from app.ai.ollama import ollama_client

    async def fake_chat(*_args, **_kwargs):
        return SimpleNamespace(
            content=(
                '{"decision": "APPROVED", "reason": "trust me", "confidence": 0.99,'
                ' "supporting_evidence": [], "contradicting_evidence": []}'
            )
        )

    monkeypatch.setattr(ollama_client, "chat", fake_chat)
    judge = MasterTradeJudge(session)
    decision = await judge._generate_decision(
        direction="BUY",
        entry_price=100.0,
        stop_loss=None,
        take_profit=110.0,
        strategy_slug="ema-crossover",
        candidate=None,
        agent_summary={},
        market_comparison={},
        indicators_analysis={},
        trend_volume={"trend": "sideways"},
        news_analysis={},
        conflicts={"conflicts": [], "agreements": [], "direction_agreement": True},
        strategy_health=JudgeStrategyHealth(strategy_slug="ema-crossover"),
        strategy_stats={"total_trades": 0, "win_rate": 0.0},
    )
    assert decision.decision == "REJECTED"
    assert decision.recommended_action == "REJECT"


@pytest.mark.asyncio
async def test_llm_can_downgrade_an_approval(session: AsyncSession, monkeypatch) -> None:
    from types import SimpleNamespace

    from app.ai.ollama import ollama_client

    async def fake_chat(*_args, **_kwargs):
        return SimpleNamespace(
            content=(
                '{"decision": "WAITING", "reason": "caution", "confidence": 0.5,'
                ' "supporting_evidence": [], "contradicting_evidence": []}'
            )
        )

    monkeypatch.setattr(ollama_client, "chat", fake_chat)
    judge = MasterTradeJudge(session)
    decision = await judge._generate_decision(
        direction="BUY",
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        strategy_slug="ema-crossover",
        candidate=None,
        agent_summary={},
        market_comparison={},
        indicators_analysis={},
        trend_volume={"trend": "sideways"},
        news_analysis={},
        conflicts={"conflicts": [], "agreements": [], "direction_agreement": True},
        strategy_health=JudgeStrategyHealth(strategy_slug="ema-crossover"),
        strategy_stats={"total_trades": 0, "win_rate": 0.0},
    )
    # Deterministic verdict would be APPROVED; the LLM may only make it stricter.
    assert decision.decision == "WAITING"
    assert decision.recommended_action == "WAIT"
