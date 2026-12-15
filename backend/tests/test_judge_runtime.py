"""Functional proofs for findings that previously had only static tests.

F12: a live Judge decision records the confirmed failure pattern it matched.
F14: a manual BUY through the real ``POST /orders`` endpoint is blocked by the
     real Judge (no Judge mocking) before any order row is created.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.entities import (
    Instrument,
    JudgeDecision,
    JudgeFailurePattern,
    JudgeLearningRecord,
    Order,
)
from app.services.judge_service import MasterTradeJudge


@pytest.mark.asyncio
async def test_f12_live_decision_records_matched_failure_pattern(db_session) -> None:
    instrument = Instrument(
        symbol="PAT", name="Pattern Co.", asset_class="equity", provider_symbol="PAT"
    )
    db_session.add(instrument)
    pattern = JudgeFailurePattern(
        strategy_slug="breakout",
        timeframe="1d",
        pattern_name="false_breakout",
        min_sample_size=5,
        failure_threshold=0.6,
        suspension_status="CONFIRMED",
    )
    db_session.add(pattern)
    now = datetime.now(timezone.utc)
    for _ in range(6):
        db_session.add(
            JudgeLearningRecord(
                direction="LONG",
                entry_price=100.0,
                exit_price=96.0,
                pnl=-4.0,
                strategy_slug="breakout",
                timeframe="1d",
                loss_classification="false_breakout",
                created_at=now,
            )
        )
    await db_session.flush()

    decision = await MasterTradeJudge(db_session).evaluate_order(
        instrument=instrument,
        direction="BUY",
        entry_price=100.0,
        quantity=1,
        stop_loss=95.0,
        take_profit=110.0,
        strategy_slug="breakout",
        timeframe="1d",
    )

    assert decision.failure_pattern_id == pattern.id
    assert decision.historical_failure_match is True
    assert decision.decision in {"WAITING", "REJECTED"}
    stored = await db_session.get(JudgeDecision, decision.id)
    assert stored.failure_pattern_id == pattern.id


@pytest.mark.asyncio
async def test_f12_no_pattern_leaves_decision_unlinked(db_session) -> None:
    instrument = Instrument(
        symbol="CLN", name="Clean Co.", asset_class="equity", provider_symbol="CLN"
    )
    db_session.add(instrument)
    await db_session.flush()

    decision = await MasterTradeJudge(db_session).evaluate_order(
        instrument=instrument,
        direction="BUY",
        entry_price=100.0,
        quantity=1,
        stop_loss=150.0,  # invalid for a long: rejected on its own merits
        take_profit=110.0,
        strategy_slug="fresh-strategy",
    )

    assert decision.failure_pattern_id is None
    assert decision.historical_failure_match is False


def test_f14_manual_order_endpoint_blocked_by_real_judge(client, monkeypatch) -> None:
    """POST /orders with an invalid long stop is refused by the real Judge."""
    from app.api import trading_routes
    from app.core.config import settings

    async def fake_quote(_instrument):
        return SimpleNamespace(is_demo=False, price=100.0)

    monkeypatch.setattr(trading_routes.market_data, "quote", fake_quote)

    async def _count_orders() -> int:
        engine = create_async_engine(settings.database_url, poolclass=NullPool)
        maker = async_sessionmaker(engine, expire_on_commit=False)
        async with maker() as session:
            count = await session.scalar(select(func.count()).select_from(Order))
        await engine.dispose()
        return int(count or 0)

    before = asyncio.run(_count_orders())
    response = client.post(
        f"{settings.api_prefix}/orders",
        json={
            "symbol": "AAPL",
            "side": "BUY",
            "quantity": 1,
            "stop_loss": 150.0,  # above entry: invalid for a long
            "take_profit": 110.0,
            "confirm_simulation": True,
        },
    )

    assert response.status_code == 409, response.text
    assert "Judge" in response.text
    assert asyncio.run(_count_orders()) == before


# ── Judge LLM contract and the /judge/analyze pipeline (receive_signal) ───────

_VALID_LLM_JSON = (
    '{"decision": "APPROVED", "reason": "Setup is clean.", "confidence": 0.7,'
    ' "supporting_evidence": ["trend up"], "contradicting_evidence": [],'
    ' "historical_failure_match": false}'
)


def _stub_market_steps(monkeypatch) -> None:
    """Replace the steps that fetch candles/news so the pipeline runs offline."""

    async def empty(self, *_args, **_kwargs):
        return {}

    async def sideways(self, *_args, **_kwargs):
        return {"trend": "sideways"}

    monkeypatch.setattr(MasterTradeJudge, "_compare_market_conditions", empty)
    monkeypatch.setattr(MasterTradeJudge, "_analyze_indicators", empty)
    monkeypatch.setattr(MasterTradeJudge, "_evaluate_trend_volume", sideways)
    monkeypatch.setattr(MasterTradeJudge, "_analyze_news_sentiment", empty)


@pytest.mark.asyncio
async def test_judge_llm_call_uses_json_mode_and_states_the_schema(db_session, monkeypatch) -> None:
    """The model must be told the schema and asked for JSON without thinking.

    Regression: DEEP/thinking mode spent the whole token budget reasoning and
    returned empty content, so every live Judge explanation was discarded.
    """
    from app.ai.ollama import ollama_client
    from app.models.entities import JudgeStrategyHealth

    captured: dict = {}

    async def fake_chat(messages, **kwargs):
        captured["messages"] = messages
        captured["kwargs"] = kwargs
        return SimpleNamespace(content=_VALID_LLM_JSON)

    monkeypatch.setattr(ollama_client, "chat", fake_chat)
    decision = await MasterTradeJudge(db_session)._generate_decision(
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

    assert captured["kwargs"]["json_mode"] is True
    assert captured["kwargs"]["mode"] == "FAST"
    system = captured["messages"][0]["content"]
    for key in ("decision", "reason", "confidence", "supporting_evidence", "contradicting_evidence"):
        assert f'"{key}"' in system
    assert "DETERMINISTIC VERDICT: APPROVED" in captured["messages"][1]["content"]
    # The valid explanation is used, not discarded.
    assert decision.reason == "Setup is clean."
    assert decision.supporting_evidence == ["trend up"]


@pytest.mark.asyncio
async def test_analyze_pipeline_records_instrument_and_strategy(db_session, monkeypatch) -> None:
    from app.ai.ollama import ollama_client

    async def fake_chat(*_args, **_kwargs):
        return SimpleNamespace(content=_VALID_LLM_JSON)

    monkeypatch.setattr(ollama_client, "chat", fake_chat)
    _stub_market_steps(monkeypatch)
    instrument = Instrument(symbol="REC", name="Rec Co.", asset_class="equity", provider_symbol="REC")
    db_session.add(instrument)
    await db_session.flush()

    decision = await MasterTradeJudge(db_session).receive_signal(
        symbol="REC",
        timeframe="1d",
        direction="BUY",
        entry_price=100.0,
        stop_loss=150.0,  # invalid long stop: deterministic REJECTED
        take_profit=110.0,
        strategy_slug="ema-crossover",
        candidate=None,
        agent_outputs={},
        market_data={},
        news_sentiment=None,
    )

    stored = await db_session.get(JudgeDecision, decision.id)
    assert stored.instrument_id == instrument.id
    assert stored.strategy_slug == "ema-crossover"
    assert stored.decision == "REJECTED"


@pytest.mark.asyncio
async def test_analyze_pipeline_blocks_approval_the_risk_engine_refuses(db_session, monkeypatch) -> None:
    """receive_signal must never report APPROVED when risk said no."""
    from app.ai.ollama import ollama_client
    from app.risk.engine import RiskDecision

    async def fake_chat(*_args, **_kwargs):
        return SimpleNamespace(content=_VALID_LLM_JSON)

    async def risk_refuses(self, decision, *_args, **_kwargs):
        assert decision.decision == "APPROVED"  # the Judge itself approved
        return RiskDecision(approved=False, reasons=["Exposure limit reached."], checks={})

    monkeypatch.setattr(ollama_client, "chat", fake_chat)
    monkeypatch.setattr(MasterTradeJudge, "_submit_to_risk_engine", risk_refuses)
    _stub_market_steps(monkeypatch)
    instrument = Instrument(symbol="RSK", name="Risk Co.", asset_class="equity", provider_symbol="RSK")
    db_session.add(instrument)
    await db_session.flush()

    decision = await MasterTradeJudge(db_session).receive_signal(
        symbol="RSK",
        timeframe="1d",
        direction="BUY",
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        strategy_slug="ema-crossover",
        candidate=None,
        agent_outputs={},
        market_data={},
        news_sentiment=None,
    )

    assert decision.decision == "BLOCKED_BY_RISK"
    assert decision.recommended_action == "BLOCK"
    assert decision.risk_approved is False
    assert decision.risk_reasons == ["Exposure limit reached."]
