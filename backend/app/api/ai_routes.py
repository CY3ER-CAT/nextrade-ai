from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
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
