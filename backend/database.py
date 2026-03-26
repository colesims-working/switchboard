"""Database connection management with WAL mode and aiosqlite."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import aiosqlite
import structlog

log = structlog.get_logger()

# Module-level connection holder
_db_path: str = ""


def _resolve_db_path(database_url: str) -> str:
    """Extract file path from sqlite URL."""
    # database_url like "sqlite+aiosqlite:///data/switchboard.db"
    prefix = "sqlite+aiosqlite:///"
    if database_url.startswith(prefix):
        return database_url[len(prefix) :]
    # Handle "sqlite+aiosqlite://:memory:" or bare ":memory:"
    if ":memory:" in database_url:
        return ":memory:"
    return database_url


async def init_db(database_url: str) -> None:
    """Initialize the database: ensure directory exists, set WAL mode and foreign keys."""
    global _db_path
    _db_path = _resolve_db_path(database_url)

    # Ensure data directory exists
    db_dir = os.path.dirname(_db_path)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    async with aiosqlite.connect(_db_path) as db:
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA foreign_keys=ON")
        log.info("database_initialized", path=_db_path, mode="WAL")


@asynccontextmanager
async def get_db() -> AsyncIterator[aiosqlite.Connection]:
    """Get a database connection with WAL mode and foreign keys enabled."""
    async with aiosqlite.connect(_db_path) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA foreign_keys=ON")
        yield db


async def check_db() -> bool:
    """Health check — verify database is accessible."""
    try:
        async with get_db() as db:
            await db.execute("SELECT 1")
        return True
    except Exception:
        return False
