from __future__ import annotations

import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text

from app.ai.ollama import ollama_client
from app.database.session import SessionLocal, engine
from app.market_data.service import market_data
from app.models.entities import InferenceLog, Signal, SystemAlert
from app.services.events import events

STARTED_AT = time.time()


def _memory() -> dict[str, Any]:
    try:
        total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
        page_size = int(subprocess.check_output(["sysctl", "-n", "hw.pagesize"], text=True).strip())
        output = subprocess.check_output(["vm_stat"], text=True)
        pages: dict[str, int] = {}
        for line in output.splitlines()[1:]:
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            digits = "".join(character for character in value if character.isdigit())
            if digits:
                pages[key.strip()] = int(digits)
        active = pages.get("Pages active", 0)
        wired = pages.get("Pages wired down", 0)
        compressed = pages.get("Pages occupied by compressor", 0)
        used = (active + wired + compressed) * page_size
        free = max(0, total - used)
        return {
            "total_bytes": total,
            "used_bytes": used,
            "free_bytes": free,
            "used_pct": round(used / total * 100, 2) if total else None,
            "compressor_bytes": compressed * page_size,
        }
    except Exception:
        try:
            usage = shutil.disk_usage("/")
            return {
                "total_bytes": None,
                "used_bytes": None,
                "free_bytes": None,
                "used_pct": None,
                "compressor_bytes": None,
                "disk": {
                    "total_bytes": usage.total,
                    "free_bytes": usage.free,
                    "used_pct": round(usage.used / usage.total * 100, 2),
                },
            }
        except Exception:
            return {"total_bytes": None, "used_bytes": None, "free_bytes": None, "used_pct": None}


def _disk() -> dict[str, Any]:
    usage = shutil.disk_usage("/")
    return {
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "used_pct": round(usage.used / usage.total * 100, 2),
    }


def _cpu() -> dict[str, Any]:
    try:
        load1, load5, load15 = os.getloadavg()
    except OSError:
        load1 = load5 = load15 = 0
    try:
        cores = int(subprocess.check_output(["sysctl", "-n", "hw.ncpu"], text=True).strip())
    except Exception:
        cores = os.cpu_count() or 1
    return {
        "load_1m": round(load1, 2),
        "load_5m": round(load5, 2),
        "load_15m": round(load15, 2),
        "cores": cores,
        "load_pct": round(min(100.0, load1 / max(cores, 1) * 100), 1),
    }


async def database_health() -> dict[str, Any]:
    started = time.perf_counter()
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
        return {
            "status": "healthy",
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "engine": engine.dialect.name,
        }
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


async def model_metrics() -> dict[str, Any]:
    async with SessionLocal() as session:
        rows = list(
            await session.execute(
                select(
                    InferenceLog.mode,
                    func.count(InferenceLog.id),
                    func.avg(InferenceLog.duration_ms),
                    func.sum(InferenceLog.output_tokens),
                ).group_by(InferenceLog.mode)
            )
        )
        errors = await session.scalar(
            select(func.count(InferenceLog.id)).where(InferenceLog.status != "OK")
        )
        recent = list(
            await session.scalars(
                select(InferenceLog).order_by(InferenceLog.created_at.desc()).limit(20)
            )
        )
    modes = {
        mode: {
            "requests": int(count or 0),
            "avg_duration_ms": round(float(avg or 0)),
            "output_tokens": int(tokens or 0),
        }
        for mode, count, avg, tokens in rows
    }
    return {
        "modes": modes,
        "errors_or_truncated": int(errors or 0),
        "recent": [
            {
                "mode": item.mode,
                "duration_ms": item.duration_ms,
                "output_tokens": item.output_tokens,
                "thinking_chars": item.thinking_chars,
                "content_chars": item.content_chars,
                "status": item.status,
                "done_reason": item.done_reason,
                "created_at": item.created_at.isoformat(),
            }
            for item in recent
        ],
    }


async def model_status() -> dict[str, Any]:
    health = await ollama_client.health()
    metrics = await model_metrics()
    return {
        **ollama_client.snapshot(),
        "health": health,
        "metrics": metrics,
        "profiles": {
            "fast": dict(ollama_client.fast),
            "deep": dict(ollama_client.deep),
        },
    }


async def system_status() -> dict[str, Any]:
    db, ollama, metrics = await _gather()
    async with SessionLocal() as session:
        alerts = list(
            await session.scalars(
                select(SystemAlert).order_by(SystemAlert.created_at.desc()).limit(10)
            )
        )
        signal_count = await session.scalar(select(func.count(Signal.id)))
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "uptime_seconds": round(time.time() - STARTED_AT),
        "backend": {"status": "healthy", "version": "1.0.0"},
        "database": db,
        "ollama": ollama,
        "market_provider": await market_data.market_status(),
        "websocket": {"connections": events.total_connections, "channels": events.channels()},
        "cpu": _cpu(),
        "memory": _memory(),
        "disk": _disk(),
        "model": metrics,
        "signals_total": int(signal_count or 0),
        "alerts": [
            {
                "id": alert.id,
                "severity": alert.severity,
                "source": alert.source,
                "message": alert.message,
                "created_at": alert.created_at.isoformat(),
                "acknowledged": alert.acknowledged,
            }
            for alert in alerts
        ],
    }


async def _gather() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    import asyncio

    db, ollama, metrics = await asyncio.gather(database_health(), ollama_client.health(), model_metrics())
    return db, ollama, metrics
