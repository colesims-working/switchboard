"""Initial schema

Revision ID: 001
Revises:
Create Date: 2026-03-25
"""
from typing import Sequence, Union

from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("PRAGMA journal_mode=WAL")
    op.execute("PRAGMA foreign_keys=ON")

    op.execute("""
        CREATE TABLE endpoints (
            id          TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            provider    TEXT NOT NULL,
            base_url    TEXT,
            api_key_enc TEXT,
            extra_config TEXT,
            models      TEXT,
            created     DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    op.execute("""
        CREATE TABLE agents (
            id              TEXT PRIMARY KEY,
            name            TEXT UNIQUE NOT NULL,
            endpoint_id     TEXT REFERENCES endpoints(id) ON DELETE RESTRICT,
            model           TEXT NOT NULL,
            system_prompt   TEXT,
            tools           TEXT,
            temperature     REAL DEFAULT 0.7,
            max_tokens      INTEGER DEFAULT 4096,
            context_strategy TEXT DEFAULT 'sliding_window',
            created         DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    op.execute("""
        CREATE TABLE capabilities (
            agent_id    TEXT REFERENCES agents(id) ON DELETE CASCADE,
            tag         TEXT NOT NULL,
            PRIMARY KEY (agent_id, tag)
        )
    """)

    op.execute("""
        CREATE TABLE sandbox_sessions (
            id           TEXT PRIMARY KEY,
            name         TEXT,
            mode         TEXT DEFAULT 'manual',
            config       TEXT,
            token_budget INTEGER DEFAULT 100000,
            status       TEXT DEFAULT 'active',
            created      DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at   DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    op.execute("""
        CREATE TABLE sandbox_agents (
            session_id  TEXT REFERENCES sandbox_sessions(id) ON DELETE CASCADE,
            agent_id    TEXT REFERENCES agents(id) ON DELETE CASCADE,
            position_x  REAL,
            position_y  REAL,
            PRIMARY KEY (session_id, agent_id)
        )
    """)

    op.execute("""
        CREATE TABLE messages (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id   TEXT REFERENCES sandbox_sessions(id) ON DELETE CASCADE,
            request_id   TEXT,
            from_type    TEXT NOT NULL,
            from_agent   TEXT,
            to_agent     TEXT NOT NULL,
            content      TEXT,
            tool_calls   TEXT,
            tool_results TEXT,
            tokens_in    INTEGER,
            tokens_out   INTEGER,
            latency_ms   REAL,
            status       TEXT DEFAULT 'success',
            error_detail TEXT,
            timestamp    DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS messages")
    op.execute("DROP TABLE IF EXISTS sandbox_agents")
    op.execute("DROP TABLE IF EXISTS sandbox_sessions")
    op.execute("DROP TABLE IF EXISTS capabilities")
    op.execute("DROP TABLE IF EXISTS agents")
    op.execute("DROP TABLE IF EXISTS endpoints")
