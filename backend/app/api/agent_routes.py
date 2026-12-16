from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.runtime import runtime
from app.agents.supervisor import supervisor
from app.api.core_routes import default_portfolio
from app.api.serializers import agent_dict, instrument_dict, signal_dict
from app.core.logging import get_logger
from app.database.session import get_db
from app.execution.simulator import pre_trade_check, submit_order
from app.market_data.service import market_data
from app.strategies.engine import evaluate_strategy
from app.models.entities import (
    AgentDefinition,
    AgentLog,
    AgentTask,
    AuditRecord,
    Instrument,
    RiskEvaluation,
    Signal,
    SignalValidation,
    Strategy,
    StrategyVersion,
)
from app.schemas.api import AnalyzeRequest, AskRequest, SignalTradeRequest, StrategyCreate, Timeframe
from app.services.events import events

logger = get_logger(__name__)
router = APIRouter(tags=["agents"])


async def _signal_context(
    session: AsyncSession, signals: list[Signal]
) -> tuple[dict[int, Instrument], dict[int, str]]:
    instrument_ids = list({signal.instrument_id for signal in signals} or [0])
    version_ids = list({signal.strategy_version_id for signal in signals if signal.strategy_version_id} or [0])
    instruments = list(await session.scalars(select(Instrument).where(Instrument.id.in_(instrument_ids))))
    versions = list(
        await session.scalars(select(StrategyVersion).where(StrategyVersion.id.in_(version_ids)))
    )
    strategy_ids = list({version.strategy_id for version in versions} or [0])
    strategies = list(await session.scalars(select(Strategy).where(Strategy.id.in_(strategy_ids))))
    strategy_names = {strategy.id: strategy.name for strategy in strategies}
    version_names = {
        version.id: strategy_names.get(version.strategy_id, "strategy") for version in versions
    }
    return {item.id: item for item in instruments}, version_names


@router.get("/agents")
async def list_agents(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    definitions = list(
        await session.scalars(select(AgentDefinition).order_by(AgentDefinition.sort_order))
    )
    tasks = list(
        await session.scalars(select(AgentTask).order_by(AgentTask.created_at.desc()).limit(200))
    )
    latest: dict[str, AgentTask] = {}
    for task in tasks:
        latest.setdefault(task.agent_id, task)
    rows = []
    for definition in definitions:
        status = runtime.status(definition.id)
        if status["status"] == "IDLE" and definition.id in latest:
            task = latest[definition.id]
            status["last_activity"] = status["last_activity"] or (
                task.completed_at.isoformat() if task.completed_at else task.created_at.isoformat()
            )
        row = agent_dict(definition, status)
        if definition.id in latest:
            row["last_task"] = {
                "id": latest[definition.id].id,
                "task_type": latest[definition.id].task_type,
                "status": latest[definition.id].status,
                "duration_ms": latest[definition.id].duration_ms,
            }
        rows.append(row)
    return {
        "agents": rows,
        "running": runtime.running_count(),
        "idle": sum(1 for row in rows if row["status"] == "IDLE"),
        "completed_tasks": int(
            await session.scalar(
                select(func.count(AgentTask.id)).where(AgentTask.status == "COMPLETED")
            )
            or 0
        ),
        "failed_tasks": int(
            await session.scalar(select(func.count(AgentTask.id)).where(AgentTask.status == "FAILED"))
            or 0
        ),
    }


@router.get("/agents/tasks")
async def agent_tasks(
    status: str | None = None,
    agent_id: str | None = None,
    limit: int = 50,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    query = select(AgentTask).order_by(AgentTask.created_at.desc()).limit(min(max(limit, 1), 200))
    if status:
        query = query.where(AgentTask.status == status.upper())
    if agent_id:
        query = query.where(AgentTask.agent_id == agent_id)
    tasks = list(await session.scalars(query))
    definitions = {
        definition.id: definition
        for definition in await session.scalars(select(AgentDefinition))
    }
    return {
        "tasks": [
            {
                "id": task.id,
                "agent_id": task.agent_id,
                "agent_name": definitions[task.agent_id].name if task.agent_id in definitions else task.agent_id,
                "task_type": task.task_type,
                "status": task.status,
                "duration_ms": task.duration_ms,
                "error": task.error,
                "input": task.input_data,
                "created_at": task.created_at.isoformat(),
                "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            }
            for task in tasks
        ]
    }


@router.get("/agents/{agent_id}")
async def agent_detail(agent_id: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    definition = await session.get(AgentDefinition, agent_id.upper())
    if definition is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    tasks = list(
        await session.scalars(
            select(AgentTask)
            .where(AgentTask.agent_id == definition.id)
            .order_by(AgentTask.created_at.desc())
            .limit(25)
        )
    )
    logs = list(
        await session.scalars(
            select(AgentLog)
            .where(AgentLog.agent_id == definition.id)
            .order_by(AgentLog.created_at.desc())
            .limit(25)
        )
    )
    return {
        "agent": agent_dict(definition, runtime.status(definition.id)),
        "tasks": [
            {
                "id": task.id,
                "task_type": task.task_type,
                "status": task.status,
                "duration_ms": task.duration_ms,
                "output": task.output_data,
                "error": task.error,
                "created_at": task.created_at.isoformat(),
                "completed_at": task.completed_at.isoformat() if task.completed_at else None,
            }
            for task in tasks
        ],
        "logs": [
            {
                "id": log.id,
                "level": log.level,
                "message": log.message,
                "created_at": log.created_at.isoformat(),
            }
            for log in logs
        ],
    }


@router.post("/agents/analyze")
async def analyze(payload: AnalyzeRequest, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        report = await supervisor.analyze(
            session, payload.symbol.upper(), payload.timeframe, deep=payload.deep
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await events.publish(
        "agents",
        {
            "type": "analysis_complete",
            "symbol": payload.symbol.upper(),
            "signal": report.get("signal"),
            "status": (report.get("validation") or {}).get("status"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    await events.publish(
        "signals",
        {
            "type": "signal_update",
            "symbol": payload.symbol.upper(),
            "signal": report.get("signal"),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    return report


@router.post("/agents/ask")
async def ask(payload: AskRequest, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await supervisor.ask(session, payload.message)


@router.get("/signals")
async def signals(
    status: str | None = None,
    symbol: str | None = None,
    limit: int = 50,
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    query = select(Signal).order_by(Signal.created_at.desc()).limit(min(max(limit, 1), 200))
    if status:
        query = query.where(Signal.status == status)
    if symbol:
        instrument = await session.scalar(select(Instrument).where(Instrument.symbol == symbol.upper()))
        if instrument is None:
            raise HTTPException(status_code=404, detail="Instrument not found")
        query = query.where(Signal.instrument_id == instrument.id)
    rows = list(await session.scalars(query))
    instruments, version_names = await _signal_context(session, rows)
    return {
        "signals": [
            signal_dict(signal, instruments.get(signal.instrument_id), version_names.get(signal.strategy_version_id or 0))
            for signal in rows
        ],
        "count": len(rows),
    }


@router.get("/signals/{signal_id}")
async def signal_detail(signal_id: int, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    signal = await session.get(Signal, signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    instrument = await session.get(Instrument, signal.instrument_id)
    instruments, version_names = await _signal_context(session, [signal])
    validations = list(
        await session.scalars(
            select(SignalValidation).where(SignalValidation.signal_id == signal.id)
        )
    )
    risk = await session.scalar(
        select(RiskEvaluation)
        .where(RiskEvaluation.signal_id == signal.id)
        .order_by(RiskEvaluation.created_at.desc())
        .limit(1)
    )
    return {
        "signal": signal_dict(
            signal,
            instruments.get(signal.instrument_id),
            version_names.get(signal.strategy_version_id or 0),
        ),
        "validations": [
            {
                "validator": item.validator,
                "status": item.status,
                "score": item.score,
                "reasons": item.reasons,
                "created_at": item.created_at.isoformat(),
            }
            for item in validations
        ],
        "risk": (
            {
                "approved": risk.approved,
                "reasons": risk.reasons,
                "position_size": risk.position_size,
                "risk_amount": risk.risk_amount,
                "metrics": risk.metrics,
                "created_at": risk.created_at.isoformat(),
            }
            if risk
            else None
        ),
    }


@router.post("/signals/{signal_id}/paper-trade")
async def paper_trade_signal(
    signal_id: int, payload: SignalTradeRequest, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    signal = await session.get(Signal, signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    if not payload.confirm_simulation:
        raise HTTPException(
            status_code=400,
            detail="Paper orders are simulated. Explicit confirmation is required.",
        )
    if signal.status != "approved":
        raise HTTPException(
            status_code=409,
            detail=f"Signal is '{signal.status}'. Only approved signals can be sent to the paper simulator.",
        )
    if signal.direction != "BUY":
        raise HTTPException(
            status_code=400,
            detail="Short selling is disabled. A SELL signal cannot open a simulated position.",
        )
    portfolio = await default_portfolio(session)
    instrument = await session.get(Instrument, signal.instrument_id)
    quote = await market_data.quote(instrument)
    if quote.is_demo:
        raise HTTPException(status_code=503, detail="Market data is demo-only; paper execution is blocked.")
    price = quote.price

    # Deterministic Judge gate: no LLM, fail closed. The risk engine still runs
    # afterwards and keeps final authority.
    from app.services.judge_service import MasterTradeJudge

    try:
        judge_decision = await MasterTradeJudge(session).evaluate_order(
            instrument=instrument,
            direction="BUY",
            entry_price=price,
            quantity=payload.quantity,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            strategy_slug=None,
            agent_outputs={},
            news_sentiment=None,
            signal_id=signal.id,
            timeframe=signal.timeframe,
        )
    except Exception as exc:
        logger.exception("Judge gate failed for signal %s", signal.id)
        raise HTTPException(
            status_code=503, detail="Judge gate unavailable; order blocked."
        ) from exc
    if judge_decision.decision != "APPROVED" or not judge_decision.risk_approved:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Master Trade Judge did not approve this order.",
                "decision": judge_decision.decision,
                "reasons": judge_decision.risk_reasons or [judge_decision.reason],
            },
        )

    decision = await pre_trade_check(
        session,
        portfolio,
        instrument,
        direction="BUY",
        quantity=payload.quantity,
        price=price,
        stop_loss=signal.stop_loss,
        take_profit=signal.take_profit,
    )
    if not decision.approved:
        raise HTTPException(status_code=409, detail={"reasons": decision.reasons, "checks": decision.checks})
    quantity = payload.quantity or decision.suggested_quantity
    order = await submit_order(
        session,
        portfolio=portfolio,
        instrument=instrument,
        side="BUY",
        quantity=quantity,
        order_type="MARKET",
        stop_loss=signal.stop_loss,
        take_profit=signal.take_profit,
        market_price=price,
        risk_decision=decision,
        reason=f"signal:{signal.id}",
        timeframe=signal.timeframe,
    )
    if order.status == "FILLED":
        signal.status = "executed"
        session.add(
            AuditRecord(
                action="signal.paper_trade",
                entity="signal",
                entity_id=signal.id,
                details={"order_id": order.id, "quantity": quantity, "price": order.fill_price},
            )
        )
        await session.commit()
    await events.publish(
        "paper",
        {
            "type": "order",
            "order_id": order.id,
            "symbol": instrument.symbol,
            "status": order.status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    return {
        "order": {
            "id": order.id,
            "status": order.status,
            "symbol": instrument.symbol,
            "side": order.side,
            "quantity": order.quantity,
            "fill_price": order.fill_price,
            "fees": order.fees,
            "reason": order.reason,
        },
        "risk": decision.as_dict(),
        "simulated": True,
    }


@router.post("/signals/{signal_id}/reject")
async def reject_signal(signal_id: int, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    signal = await session.get(Signal, signal_id)
    if signal is None:
        raise HTTPException(status_code=404, detail="Signal not found")
    signal.status = "rejected"
    session.add(
        AuditRecord(
            action="signal.rejected",
            entity="signal",
            entity_id=signal.id,
            details={"reason": "manual review"},
        )
    )
    await session.commit()
    return {"ok": True, "signal_id": signal.id, "status": signal.status}


@router.get("/strategies")
async def strategies(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    rows = list(await session.scalars(select(Strategy).order_by(Strategy.name)))
    versions = list(await session.scalars(select(StrategyVersion)))
    by_strategy: dict[int, list[StrategyVersion]] = {}
    for version in versions:
        by_strategy.setdefault(version.strategy_id, []).append(version)
    return {
        "strategies": [
            {
                "id": strategy.id,
                "name": strategy.name,
                "slug": strategy.slug,
                "description": strategy.description,
                "category": strategy.category,
                "is_active": strategy.is_active,
                "versions": [
                    {
                        "id": version.id,
                        "version": version.version,
                        "parameters": version.parameters,
                        "entry_rules": version.entry_rules,
                        "exit_rules": version.exit_rules,
                        "risk_config": version.risk_config,
                        "is_current": version.is_current,
                    }
                    for version in sorted(by_strategy.get(strategy.id, []), key=lambda item: item.version, reverse=True)
                ],
            }
            for strategy in rows
        ]
    }


@router.get("/strategies/{slug}")
async def strategy_detail(slug: str, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    strategy = await session.scalar(select(Strategy).where(Strategy.slug == slug))
    if strategy is None:
        raise HTTPException(status_code=404, detail="Strategy not found")
    versions = list(
        await session.scalars(
            select(StrategyVersion)
            .where(StrategyVersion.strategy_id == strategy.id)
            .order_by(StrategyVersion.version.desc())
        )
    )
    return {
        "strategy": {
            "id": strategy.id,
            "name": strategy.name,
            "slug": strategy.slug,
            "description": strategy.description,
            "category": strategy.category,
            "versions": [
                {
                    "id": version.id,
                    "version": version.version,
                    "parameters": version.parameters,
                    "entry_rules": version.entry_rules,
                    "exit_rules": version.exit_rules,
                    "risk_config": version.risk_config,
                    "is_current": version.is_current,
                }
                for version in versions
            ],
        }
    }


@router.get("/strategies/{slug}/evaluate")
async def evaluate_strategy_now(
    slug: str,
    symbol: str,
    timeframe: Timeframe = "1d",
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    strategy = await session.scalar(select(Strategy).where(Strategy.slug == slug))
    if strategy is None:
        raise HTTPException(status_code=404, detail="Strategy not found")
    instrument = await session.scalar(
        select(Instrument).where(Instrument.symbol == symbol.upper())
    )
    if instrument is None:
        raise HTTPException(status_code=404, detail="Instrument not found")
    version = await session.scalar(
        select(StrategyVersion)
        .where(StrategyVersion.strategy_id == strategy.id)
        .order_by(StrategyVersion.version.desc())
        .limit(1)
    )
    frame = await market_data.candles(instrument, timeframe=timeframe, limit=400)
    candidate = evaluate_strategy(slug, frame.dataframe, version.parameters if version else {})
    return {
        "strategy": strategy.name,
        "slug": slug,
        "symbol": instrument.symbol,
        "timeframe": timeframe,
        "source": frame.source,
        "is_demo": frame.is_demo,
        "signal": (
            {
                "direction": candidate.direction,
                "entry": candidate.entry_price,
                "stop_loss": candidate.stop_loss,
                "take_profit": candidate.take_profit,
                "risk_reward": candidate.risk_reward,
                "confidence": candidate.confidence,
                "evidence_score": candidate.evidence_score,
                "reasons": candidate.reasons,
                "indicators": candidate.indicators,
                "conditions_met": candidate.conditions_met,
                "conditions_total": candidate.conditions_total,
            }
            if candidate
            else None
        ),
        "message": (
            "No entry conditions are currently satisfied."
            if candidate is None
            else "Strategy conditions are currently satisfied."
        ),
    }


@router.post("/strategies")
async def create_strategy(payload: StrategyCreate, session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    existing = await session.scalar(select(Strategy).where(Strategy.slug == payload.slug))
    if existing is not None:
        # Save a new version rather than discarding history.
        latest = await session.scalar(
            select(StrategyVersion)
            .where(StrategyVersion.strategy_id == existing.id)
            .order_by(StrategyVersion.version.desc())
            .limit(1)
        )
        version = StrategyVersion(
            strategy_id=existing.id,
            version=(latest.version + 1) if latest else 1,
            parameters=payload.parameters,
            entry_rules=payload.entry_rules,
            exit_rules=payload.exit_rules,
            risk_config=payload.risk_config,
            is_current=True,
        )
        session.add(version)
        await session.commit()
        return {"ok": True, "strategy_id": existing.id, "version": version.version, "created": False}
    strategy = Strategy(
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        category=payload.category,
    )
    session.add(strategy)
    await session.flush()
    session.add(
        StrategyVersion(
            strategy_id=strategy.id,
            version=1,
            parameters=payload.parameters,
            entry_rules=payload.entry_rules,
            exit_rules=payload.exit_rules,
            risk_config=payload.risk_config,
            is_current=True,
        )
    )
    await session.commit()
    return {"ok": True, "strategy_id": strategy.id, "version": 1, "created": True}
