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


async def init_db() -> None:
    from app.models import entities  # noqa: F401
    from app.database.base import Base

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        # Migration: add timeframe column to trades table if missing
        from sqlalchemy import text
        result = await connection.execute(text("PRAGMA table_info(trades)"))
        columns = [row[1] for row in result.fetchall()]
        if 'timeframe' not in columns:
            # Add timeframe column as NULLABLE, no default value
            # Old rows will keep NULL; new rows get default from application logic
            await connection.execute(text("ALTER TABLE trades ADD COLUMN timeframe TEXT"))