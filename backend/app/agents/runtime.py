from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.context import AnalysisContext
from app.core.logging import get_logger
from app.models.entities import AgentDefinition, AgentLog, AgentTask

logger = get_logger(__name__)


class BaseAgent:
    id: str = ""
    name: str = ""
    mode: str = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        raise NotImplementedError

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "mode": self.mode}


class AgentRuntime:
    """Tracks real agent state so the UI never shows fabricated activity."""

    def __init__(self) -> None:
        self._status: dict[str, dict[str, Any]] = {}
        self._history: dict[str, list[dict[str, Any]]] = {}
        self._active: dict[str, int] = {}

    def _entry(self, agent_id: str) -> dict[str, Any]:
        return self._status.setdefault(
            agent_id,
            {
                "status": "IDLE",
                "current_task": None,
                "last_activity": None,
                "last_output": None,
                "errors": 0,
                "runs": 0,
                "avg_duration_ms": 0,
                "total_duration_ms": 0,
            },
        )

    def status(self, agent_id: str) -> dict[str, Any]:
        return dict(self._entry(agent_id))

    def all_status(self) -> dict[str, dict[str, Any]]:
        return {agent_id: dict(value) for agent_id, value in self._status.items()}

    def running_count(self) -> int:
        return sum(1 for entry in self._status.values() if entry["status"] == "RUNNING")

    async def run(
        self,
        session: AsyncSession,
        agent: BaseAgent,
        task_type: str,
        context: AnalysisContext,
    ) -> dict[str, Any]:
        entry = self._entry(agent.id)
        entry["status"] = "RUNNING"
        entry["current_task"] = task_type
        entry["last_activity"] = datetime.now(timezone.utc).isoformat()
        started = time.perf_counter()

        definition = await session.get(AgentDefinition, agent.id)
        task = AgentTask(
            agent_id=agent.id,
            task_type=task_type,
            status="RUNNING",
            input_data={
                "symbol": context.instrument.symbol,
                "timeframe": context.timeframe,
            },
            started_at=datetime.now(timezone.utc),
        )
        session.add(task)
        await session.flush()
        # Release the SQLite write lock before the agent runs. Otherwise telemetry
        # writes from a separate session can block behind a long inference call.
        await session.commit()

        try:
            output = await agent.execute(task_type, context)
            duration_ms = int((time.perf_counter() - started) * 1000)
            task.status = "COMPLETED"
            task.output_data = output
            task.completed_at = datetime.now(timezone.utc)
            task.duration_ms = duration_ms
            entry["status"] = "IDLE"
            entry["current_task"] = None
            entry["last_output"] = output
            entry["last_activity"] = datetime.now(timezone.utc).isoformat()
            entry["runs"] += 1
            entry["total_duration_ms"] += duration_ms
            entry["avg_duration_ms"] = int(entry["total_duration_ms"] / entry["runs"])
            session.add(
                AgentLog(
                    agent_id=agent.id,
                    task_id=task.id,
                    level="INFO",
                    message=f"{task_type} completed in {duration_ms} ms",
                )
            )
            self._history.setdefault(agent.id, []).append(
                {"task_type": task_type, "duration_ms": duration_ms, "status": "COMPLETED"}
            )
            await session.commit()
            return output
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            logger.exception("Agent %s failed", agent.id)
            task.status = "FAILED"
            task.error = str(exc)[:1000]
            task.completed_at = datetime.now(timezone.utc)
            task.duration_ms = duration_ms
            entry["status"] = "FAILED"
            entry["current_task"] = None
            entry["errors"] += 1
            entry["last_activity"] = datetime.now(timezone.utc).isoformat()
            session.add(
                AgentLog(
                    agent_id=agent.id,
                    task_id=task.id,
                    level="ERROR",
                    message=str(exc)[:800],
                )
            )
            await session.commit()
            return {"error": str(exc), "agent": agent.id}


runtime = AgentRuntime()
