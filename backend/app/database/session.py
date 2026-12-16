from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings


engine = create_async_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,
    connect_args={"timeout": 30} if settings.database_url.startswith("sqlite") else {},
)


if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()


SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# Columns added to existing tables after their first release. ``create_all`` only
# creates missing tables, never missing columns, so an older local database must
# be upgraded in place. Each entry is additive and nullable: existing rows keep
# NULL, which callers treat as "unknown".
_ADDITIVE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("orders", "timeframe", "VARCHAR(8)"),
    ("trades", "timeframe", "VARCHAR(8)"),
    ("portfolios", "day_start_equity", "FLOAT"),
    ("portfolios", "day_start_date", "VARCHAR(10)"),
    ("portfolios", "peak_equity", "FLOAT"),
)


async def _add_missing_columns(connection) -> None:
    from sqlalchemy import text

    for table, column, ddl_type in _ADDITIVE_COLUMNS:
        rows = await connection.execute(text(f"PRAGMA table_info({table})"))
        existing = {row[1] for row in rows.fetchall()}
        if existing and column not in existing:
            await connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))


async def init_db() -> None:
    from app.models import entities  # noqa: F401
    from app.database.base import Base

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        if settings.database_url.startswith("sqlite"):
            await _add_missing_columns(connection)
