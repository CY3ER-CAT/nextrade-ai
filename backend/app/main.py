from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import agent_routes, ai_routes, alerts_routes, autopilot_routes, binary_routes, core_routes, market_routes, trading_routes, ws_routes
from app.core.config import PROJECT_ROOT, settings
from app.core.logging import configure_logging, get_logger
from app.database.seed import seed_database
from app.database.session import SessionLocal, init_db
from app.services.settings import apply_model_settings
from app.ai.ollama import ollama_client

logger = get_logger(__name__)


async def _heartbeat() -> None:
    from app.services.events import events

    while True:
        await asyncio.sleep(15)
        if events.total_connections:
            await events.publish(
                "health",
                {
                    "type": "heartbeat",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "queue_depth": ollama_client.snapshot()["queue_depth"],
                },
            )


async def _resting_orders() -> None:
    """Fill limit orders whose price arrives, whether or not a page is open."""
    while True:
        await asyncio.sleep(30)
        try:
            async with SessionLocal() as session:
                await trading_routes.process_resting_orders(session)
        except Exception:
            logger.exception("Checking resting limit orders failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    logger.info("Starting NEXTRADE AI %s", settings.version)
    await init_db()
    async with SessionLocal() as session:
        await seed_database(session)
        await apply_model_settings(session)
    tasks = [asyncio.create_task(_heartbeat())]
    if settings.environment != "test":
        tasks.append(asyncio.create_task(_resting_orders()))
    if settings.warm_on_startup:
        app.state.warm_task = asyncio.create_task(ollama_client.warm())
    from app.autopilot.engine import autopilot, load_config

    from app.binary.engine import binary_engine
    from app.binary.engine import load_config as load_binary_config

    async with SessionLocal() as session:
        if (await load_config(session)).enabled:
            autopilot.start()
        # The test suite must never start live background work.
        if settings.environment != "test" and (await load_binary_config(session)).enabled:
            binary_engine.start()
    logger.info("API ready at %s", settings.api_prefix)
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await autopilot.stop()
        await binary_engine.stop()
        from app.services.notifier import notifier

        await notifier.drain()
        await ollama_client.close()
        from app.market_data.service import market_data

        await market_data.close()
        logger.info("NEXTRADE AI stopped")


app = FastAPI(
    title="NEXTRADE AI",
    description=(
        "Local multi-agent trading intelligence and paper-trading platform. "
        "All execution is simulated; market data is delayed public data or explicitly labelled DEMO data."
    ),
    version=settings.version,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(core_routes.router, prefix=settings.api_prefix)
app.include_router(market_routes.router, prefix=settings.api_prefix)
app.include_router(ai_routes.router, prefix=settings.api_prefix)
app.include_router(agent_routes.router, prefix=settings.api_prefix)
app.include_router(autopilot_routes.router, prefix=settings.api_prefix)
app.include_router(alerts_routes.router, prefix=settings.api_prefix)
app.include_router(binary_routes.router, prefix=settings.api_prefix)
app.include_router(trading_routes.router, prefix=settings.api_prefix)
app.include_router(ws_routes.router)
app.include_router(ws_routes.router, prefix=settings.api_prefix)
from app.api.judge_routes import router as judge_router  # noqa: E402
app.include_router(judge_router, prefix=settings.api_prefix, tags=["Master Trade Judge"])


@app.exception_handler(RequestValidationError)
async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # The rejected input is left out: echoing Infinity back is not valid JSON
    # and turned a plain 422 into a crash.
    errors = [{key: item[key] for key in ("type", "loc", "msg") if key in item} for item in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.exception_handler(Exception)
async def unhandled_exception(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled API error")
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "type": exc.__class__.__name__},
    )


def mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built single-page app; unknown paths return its index page."""
    root = dist.resolve()
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith(("api/", "ws/")):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (root / full_path).resolve()
        # Encoded "../" or an absolute path must never reach files outside the build.
        if candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(root / "index.html")


FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    mount_frontend(app, FRONTEND_DIST)
