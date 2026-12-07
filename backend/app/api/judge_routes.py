from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.database.session import get_db
from app.models.entities import JudgeDecision, JudgeFailurePattern, JudgeStrategyHealth, JudgeLearningRecord, TradeLossAnalysis, Instrument
from app.services.judge_service import MasterTradeJudge

logger = get_logger(__name__)

router = APIRouter(prefix="/judge", tags=["Master Trade Judge"])


@router.post("/analyze", response_model=dict[str, Any])
async def analyze_signal(
    symbol: str = Query(..., description="Trading symbol"),
    timeframe: str = Query("1d", description="Candle timeframe"),
    direction: str = Query(..., description="Order direction: BUY or SELL"),
    entry_price: float = Query(..., description="Entry price"),
    stop_loss: float | None = Query(None, description="Stop-loss price"),
    take_profit: float | None = Query(None, description="Take-profit price"),
    strategy_slug: str | None = Query(None, description="Strategy identifier"),
    deep: bool = Query(True, description="Use DEEP mode (slower, more thorough)"),
    session: AsyncSession = Depends(get_db),
):
    """Analyze a trading signal through the Master Trade Judge pipeline.

    Goes through the full 15-step workflow:
    1. Receive proposed signal
    2. Collect 20 specialist agent outputs
    3. Retrieve historical trades
    4. Retrieve losing trade records
    5. Retrieve strategy performance
    6. Compare market conditions vs losing setups
    7. Examine indicators and patterns
    8. Evaluate trend and volume confirmation
    9. Check news and sentiment
    10. Identify conflicting evidence
    11. Calculate strategy statistics
    12. Generate structured decision via Ollama
    13. Submit to independent risk engine
    14. Apply mode authorization
    15. Record the decision
    """
    from app.services.judge_service import MasterTradeJudge

    if direction not in ("BUY", "SELL"):
        raise HTTPException(status_code=400, detail="direction must be BUY or SELL")

    # Real inputs only. Run the actual supervisor pipeline so the Judge sees the
    # same agent outputs, market data and sentiment the rest of the app produces.
    from app.agents.supervisor import SupervisorAgent

    report = await SupervisorAgent().analyze(
        session, symbol.upper(), timeframe, quote=True, deep=deep
    )
    if report.get("is_demo"):
        raise HTTPException(
            status_code=503,
            detail="Only DEMO market data is available; Judge analysis is blocked.",
        )
    agent_outputs = report.get("agent_outputs") or {}
    if not agent_outputs:
        raise HTTPException(
            status_code=503,
            detail="No real agent outputs are available; Judge analysis is blocked.",
        )
    market_data = {
        "volume": report.get("volume") or {},
        "indicators": report.get("indicators") or {},
    }
    sentiment = report.get("sentiment") or {}
    news_sentiment = {
        "sentiment_label": (
            sentiment.get("label")
            or sentiment.get("sentiment_label")
            or "neutral"
        ),
        "sentiment_score": sentiment.get(
            "score", sentiment.get("sentiment_score", 0.0)
        ),
        "sample_size": sentiment.get("sample_size", 0),
        "headlines": sentiment.get("headlines") or [],
    }

    judge = MasterTradeJudge(session)

    try:
        decision = await judge.receive_signal(
            symbol=symbol.upper(),
            timeframe=timeframe,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            strategy_slug=strategy_slug,
            candidate=None,
            agent_outputs=agent_outputs,
            market_data=market_data,
            news_sentiment=news_sentiment,
        )

        return {
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "decision": decision.decision,
            "reason": decision.reason,
            "confidence": round(decision.confidence, 3) if decision.confidence else None,
            "supporting_evidence": decision.supporting_evidence,
            "contradicting_evidence": decision.contradicting_evidence,
            "historical_failure_match": decision.historical_failure_match,
            "strategy_health": decision.strategy_health,
            "recommended_action": decision.recommended_action,
            "requires_risk_validation": decision.requires_risk_validation,
            "risk_approved": decision.risk_approved,
            "risk_reasons": decision.risk_reasons,
        }

    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        logger.error("Judge analysis failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Judge analysis error: {str(exc)}")


@router.get("/history", response_model=dict[str, Any])
async def get_decision_history(
    symbol: str | None = Query(None, description="Filter by symbol"),
    limit: int = Query(50, description="Maximum records"),
    session: AsyncSession = Depends(get_db),
):
    """Get the Master Trade Judge decision history."""
    from app.models.entities import JudgeDecision, Instrument

    stmt = select(JudgeDecision).order_by(JudgeDecision.decision_timestamp.desc())

    if symbol:
        instr = await session.scalar(select(Instrument).where(Instrument.symbol == symbol.upper()))
        if instr is None:
            raise HTTPException(status_code=404, detail=f"Instrument {symbol} not found")
        stmt = stmt.where(JudgeDecision.instrument_id == instr.id)

    result = await session.scalars(stmt.limit(limit))
    decisions = result.all()

    return {
        "decisions": [
            {
                "id": d.id,
                "decision": d.decision,
                "symbol": (
                    (await session.scalar(select(Instrument).where(Instrument.id == d.instrument_id)) or type("", (), {"symbol": "Unknown"}))
                ).symbol if d.instrument_id else "Unknown",
                "strategy_slug": d.strategy_slug,
                "decision_timestamp": d.decision_timestamp.isoformat() if d.decision_timestamp else None,
                "reason": d.reason[:100] if d.reason else "",
                "historical_failure_match": d.historical_failure_match,
                "risk_approved": d.risk_approved,
                "recommended_action": d.recommended_action,
            }
            for d in decisions
        ],
        "total": limit,
    }


@router.get("/strategy-health/{strategy_slug}", response_model=dict[str, Any])
async def get_strategy_health(
    strategy_slug: str,
    session: AsyncSession = Depends(get_db),
):
    """Get strategy performance and health classification."""
    from app.models.entities import JudgeStrategyHealth

    stmt = select(JudgeStrategyHealth).where(JudgeStrategyHealth.strategy_slug == strategy_slug)
    result = await session.scalar(stmt)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Strategy health not found for {strategy_slug}")

    return {
        "strategy_slug": result.strategy_slug,
        "total_trades": result.total_trades or 0,
        "winning_trades": result.winning_trades or 0,
        "losing_trades": result.losing_trades or 0,
        "win_rate": round(result.win_rate, 3) if result.win_rate else 0.0,
        "profit_factor": round(result.profit_factor, 3) if result.profit_factor else 0.0,
        "expectancy": round(result.expectancy, 4) if result.expectancy else 0.0,
        "max_drawdown": round(result.max_drawdown, 2) if result.max_drawdown else 0.0,
        "consecutive_losses": result.consecutive_losses or 0,
        "health_classification": result.health_classification or "HEALTHY",
        "last_updated_at": result.last_updated_at.isoformat() if result.last_updated_at else None,
    }


@router.get("/failure-patterns", response_model=dict[str, Any])
async def get_failure_patterns(
    strategy_slug: str | None = Query(None, description="Filter by strategy"),
    session: AsyncSession = Depends(get_db),
):
    """Get historical failure patterns for repeated losing signal protection."""
    from app.models.entities import JudgeFailurePattern

    stmt = select(JudgeFailurePattern)
    if strategy_slug:
        stmt = stmt.where(JudgeFailurePattern.strategy_slug == strategy_slug)

    result = await session.scalars(stmt.order_by(JudgeFailurePattern.total_failures.desc()))
    patterns = result.all()

    return {
        "patterns": [
            {
                "pattern_name": p.pattern_name,
                "associated_indicators": p.associated_indicators,
                "associated_patterns": p.associated_patterns,
                "associated_volatility_range": p.associated_volatility_range,
                "associated_volume_condition": p.associated_volume_condition,
                "associated_market_context": p.associated_market_context,
                "associated_news_sentiment": p.associated_news_sentiment,
                "min_sample_size": p.min_sample_size,
                "failure_threshold": p.failure_threshold,
                "total_occurrences": p.total_occurrences,
                "total_failures": p.total_failures,
                "failure_rate": round(p.failure_rate, 3) if p.failure_rate else 0.0,
                "consecutive_failures": p.consecutive_failures,
                "suspension_status": p.suspension_status,
            }
            for p in patterns
        ]
    }


@router.post("/loss-analysis", response_model=dict[str, Any])
async def record_loss_analysis(
    trade_id: int = ...,
    direction: str = ...,
    entry_price: float = ...,
    exit_price: float = ...,
    pnl: float = ...,
    strategy_slug: str | None = ...,
    session: AsyncSession = Depends(get_db),
):
    """Record post-trade loss analysis for the learning engine."""
    from app.models.entities import TradeLossAnalysis
    from app.services.judge_service import MasterTradeJudge

    judge = MasterTradeJudge(session)

    analysis = await judge.record_trade_loss_analysis(
        trade_id=trade_id,
        direction=direction,
        entry_price=entry_price,
        exit_price=exit_price,
        pnl=pnl,
        strategy_slug=strategy_slug,
    )

    return {
        "trade_id": analysis.trade_id,
        "loss_classification": analysis.loss_classification,
        "classified_at": analysis.analyzed_at.isoformat() if analysis.analyzed_at else None,
        "classification_confidence": analysis.classification_confidence,
    }


@router.get("/learning-records", response_model=dict[str, Any])
async def get_learning_records(
    strategy_slug: str | None = Query(None, description="Filter by strategy"),
    limit: int = Query(50, description="Maximum records"),
    session: AsyncSession = Depends(get_db),
):
    """Get learning engine records from completed trades."""
    from app.models.entities import JudgeLearningRecord

    stmt = select(JudgeLearningRecord).order_by(JudgeLearningRecord.created_at.desc())

    if strategy_slug:
        stmt = stmt.where(JudgeLearningRecord.strategy_slug == strategy_slug)

    result = await session.scalars(stmt.limit(limit))
    records = result.all()

    return {
        "records": [
            {
                "id": r.id,
                "strategy_slug": r.strategy_slug,
                "direction": r.direction,
                "pnl": r.pnl,
                "judge_decision": r.judge_decision,
                "loss_classification": r.loss_classification,
                "identified_issues": r.identified_issues,
                "improvement_hypotheses": r.improvement_hypotheses,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in records
        ],
        "total": limit,
    }


@router.get("/instrument/{symbol}/status", response_model=dict[str, Any])
async def get_judge_status(
    symbol: str,
    session: AsyncSession = Depends(get_db),
):
    """Get the current Judge status for an instrument."""
    from app.models.entities import Instrument, JudgeDecision

    instr = await session.scalar(select(Instrument).where(Instrument.symbol == symbol.upper()))
    if instr is None:
        raise HTTPException(status_code=404, detail=f"Instrument {symbol} not found")

    # Get the most recent decision
    stmt = select(JudgeDecision).where(JudgeDecision.instrument_id == instr.id).order_by(
        JudgeDecision.decision_timestamp.desc()
    )
    result = await session.scalar(stmt)
    latest_decision = result

    # Get strategy health for strategies used with this instrument
    stmt2 = (
        select(JudgeStrategyHealth).join(Signal, JudgeStrategyHealth.strategy_slug == Signal.strategy)  # type: ignore[attr-defined]
        .where(Signal.instrument_id == instr.id)
        .distinct()
    )
    # Simplified - just return basic info

    return {
        "instrument": symbol.upper(),
        "latest_decision": latest_decision.decision if latest_decision else "NO_DECISIONS",
        "latest_decision_timestamp": (
            latest_decision.decision_timestamp.isoformat() if latest_decision and latest_decision.decision_timestamp else None
        ),
        "total_decisions": 0,  # would query count
    }