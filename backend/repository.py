"""Repository pattern for database access.

Abstracts SQL behind a clean async interface, making future PostgreSQL migration straightforward.
"""

from typing import Any

import aiosqlite


class BaseRepository:
    """Base repository with common CRUD operations."""

    def __init__(self, db: aiosqlite.Connection, table: str):
        self._db = db
        self._table = table

    async def get_by_id(self, id: str) -> dict[str, Any] | None:
        cursor = await self._db.execute(f"SELECT * FROM {self._table} WHERE id = ?", (id,))  # noqa: S608
        row = await cursor.fetchone()
        if row is None:
            return None
        return dict(row)

    async def get_all(self) -> list[dict[str, Any]]:
        cursor = await self._db.execute(f"SELECT * FROM {self._table} ORDER BY created DESC")  # noqa: S608
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def insert(self, data: dict[str, Any]) -> dict[str, Any]:
        columns = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        await self._db.execute(
            f"INSERT INTO {self._table} ({columns}) VALUES ({placeholders})",  # noqa: S608
            tuple(data.values()),
        )
        await self._db.commit()
        return data

    async def update(self, id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        if not data:
            return await self.get_by_id(id)
        set_clause = ", ".join(f"{k} = ?" for k in data)
        values = list(data.values()) + [id]
        await self._db.execute(
            f"UPDATE {self._table} SET {set_clause} WHERE id = ?",  # noqa: S608
            values,
        )
        await self._db.commit()
        return await self.get_by_id(id)

    async def delete(self, id: str) -> bool:
        cursor = await self._db.execute(f"DELETE FROM {self._table} WHERE id = ?", (id,))  # noqa: S608
        await self._db.commit()
        return cursor.rowcount > 0


class EndpointRepository(BaseRepository):
    def __init__(self, db: aiosqlite.Connection):
        super().__init__(db, "endpoints")


class AgentRepository(BaseRepository):
    def __init__(self, db: aiosqlite.Connection):
        super().__init__(db, "agents")

    async def get_by_name(self, name: str) -> dict[str, Any] | None:
        cursor = await self._db.execute("SELECT * FROM agents WHERE name = ?", (name,))
        row = await cursor.fetchone()
        return dict(row) if row else None


class SessionRepository(BaseRepository):
    def __init__(self, db: aiosqlite.Connection):
        super().__init__(db, "sandbox_sessions")


class MessageRepository:
    def __init__(self, db: aiosqlite.Connection):
        self._db = db

    async def insert(self, data: dict[str, Any]) -> dict[str, Any]:
        columns = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        cursor = await self._db.execute(
            f"INSERT INTO messages ({columns}) VALUES ({placeholders})",
            tuple(data.values()),
        )
        await self._db.commit()
        data["id"] = cursor.lastrowid
        return data

    async def get_by_session(self, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        cursor = await self._db.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY timestamp DESC LIMIT ?",
            (session_id, limit),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in reversed(list(rows))]

    async def get_token_sum(self, session_id: str) -> int:
        cursor = await self._db.execute(
            "SELECT COALESCE(SUM(tokens_in), 0) + COALESCE(SUM(tokens_out), 0) FROM messages WHERE session_id = ?",
            (session_id,),
        )
        row = await cursor.fetchone()
        return row[0] if row else 0
