from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.ollama import ollama_client
from app.database.session import get_db
from app.schemas.api import AskRequest, AnalyzeRequest

router = APIRouter(tags=["ai"])


@router.get("/ai/health")
async def ai_health() -> dict[str, Any]:
    return await ollama_client.health()


@router.post("/ai/warm")
async def ai_warm() -> dict[str, Any]:
    warmed = await ollama_client.warm()
    return {"warmed": warmed, "snapshot": ollama_client.snapshot()}


@router.get("/ai/inference-logs")
async def inference_logs(
    limit: int = 100, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    from app.models.entities import InferenceLog

    rows = list(
        await session.scalars(
            select(InferenceLog).order_by(desc(InferenceLog.created_at)).limit(min(max(limit, 1), 500))
        )
    )
    return {
        "logs": [
            {
                "id": row.id,
                "mode": row.mode,
                "model": row.model,
                "prompt_tokens": row.prompt_tokens,
                "output_tokens": row.output_tokens,
                "thinking_chars": row.thinking_chars,
                "content_chars": row.content_chars,
                "duration_ms": row.duration_ms,
                "status": row.status,
                "done_reason": row.done_reason,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    }


# ── Judge model: local Ollama or Claude (via the signed-in claude CLI) ────────


class JudgeModelUpdate(BaseModel):
    provider: Literal["ollama", "claude"]
    claude_model: Literal["sonnet", "opus", "haiku"] = "opus"


@router.get("/ai/judge-model")
async def get_judge_model(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    from app.ai.claude_cli import claude_cli
    from app.services.judge_service import judge_model_choice

    provider, claude_model = await judge_model_choice(session)
    return {
        "provider": provider,
        "claude_model": claude_model,
        "claude": await claude_cli.status(),
    }


@router.put("/ai/judge-model")
async def set_judge_model(
    payload: JudgeModelUpdate, session: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    from app.models.entities import AuditRecord, Setting
    from app.services.judge_service import JUDGE_AI_SETTING

    value = {"provider": payload.provider, "claude_model": payload.claude_model}
    row = await session.scalar(select(Setting).where(Setting.key == JUDGE_AI_SETTING))
    if row is None:
        session.add(Setting(key=JUDGE_AI_SETTING, value=value))
    else:
        row.value = value
    session.add(AuditRecord(action="settings.judge_model", entity="settings", details=value))
    await session.commit()
    return await get_judge_model(session)


@router.post("/ai/judge-model/test")
async def test_judge_model(session: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Send one small Judge request to the configured model and report the result."""
    import time

    from app.services.judge_service import MasterTradeJudge, judge_model_choice

    provider, claude_model = await judge_model_choice(session)
    judge = MasterTradeJudge(session)
    started = time.perf_counter()
    try:
        raw = await judge._ask_judge_model(
            "FACTS:\n  - Trend: sideways\n  - RSI: 48\n  - Agents: 2 BUY, 13 HOLD\n\n"
            "DETERMINISTIC VERDICT: WAITING\n"
            "DETERMINISTIC REASON: Conflicting evidence: agent_direction_disagreement"
        )
    except Exception as exc:
        return {"ok": False, "provider": provider, "claude_model": claude_model, "error": str(exc)}
    parsed = judge._parse_judge_json(raw)
    return {
        "ok": not parsed.get("parse_error"),
        "provider": provider,
        "claude_model": claude_model,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "decision": parsed.get("decision"),
        "reason": parsed.get("reason"),
    }
