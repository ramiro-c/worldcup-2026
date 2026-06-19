"""SQLite async engine — fuente de verdad local.

El engine se crea de forma perezosa (sin I/O en import) para que tests que
importan routers/providers con mocks no toquen la DB.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_maker: async_sessionmaker[AsyncSession] | None = None


def _db_url() -> str:
    path = os.environ.get("COPA_DB_PATH")
    if path == ":memory:":
        return "sqlite+aiosqlite:///:memory:"
    if not path:
        path = Path(__file__).resolve().parent.parent / "data" / "copa2026.db"
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{p}"


def get_engine() -> AsyncEngine:
    global _engine, _session_maker
    if _engine is None:
        _engine = create_async_engine(_db_url(), future=True)
        _session_maker = async_sessionmaker(
            _engine, expire_on_commit=False, class_=AsyncSession
        )
    return _engine


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    get_engine()
    assert _session_maker is not None
    async with _session_maker() as session:
        yield session


async def init_db() -> None:
    """Crea las tablas si no existen."""
    import db.models  # noqa: F401  (registra los modelos en Base.metadata)

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
