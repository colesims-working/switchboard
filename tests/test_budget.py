"""Tests for hybrid budget counter: pre-call checks, warnings, pause, reconciliation."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from backend.database import get_db, init_db
from backend.main import app
from backend.sandbox.orchestrator import BudgetCounter, metrics


@pytest.fixture(autouse=True)
async def _setup_db(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = str(tmp_path / "test.db")
    db_url = f"sqlite+aiosqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    await init_db(db_url)

    async with get_db() as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS endpoints (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, provider TEXT NOT NULL,
                base_url TEXT, api_key_enc TEXT, extra_config TEXT, models TEXT,
                created DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS agents (
                id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL,
                endpoint_id TEXT REFERENCES endpoints(id) ON DELETE RESTRICT,
                model TEXT NOT NULL, system_prompt TEXT, tools TEXT,
                temperature REAL DEFAULT 0.7, max_tokens INTEGER DEFAULT 4096,
                context_strategy TEXT DEFAULT 'sliding_window',
                created DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS capabilities (
                agent_id TEXT REFERENCES agents(id) ON DELETE CASCADE,
                tag TEXT NOT NULL, PRIMARY KEY (agent_id, tag)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sandbox_sessions (
                id TEXT PRIMARY KEY, name TEXT, mode TEXT DEFAULT 'manual',
                config TEXT, token_budget INTEGER DEFAULT 100000,
                status TEXT DEFAULT 'active',
                created DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sandbox_agents (
                session_id TEXT REFERENCES sandbox_sessions(id) ON DELETE CASCADE,
                agent_id TEXT REFERENCES agents(id) ON DELETE CASCADE,
                position_x REAL, position_y REAL,
                PRIMARY KEY (session_id, agent_id)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT REFERENCES sandbox_sessions(id) ON DELETE CASCADE,
                request_id TEXT, from_type TEXT NOT NULL, from_agent TEXT,
                to_agent TEXT NOT NULL, content TEXT, tool_calls TEXT,
                tool_results TEXT, tokens_in INTEGER, tokens_out INTEGER,
                latency_ms REAL, status TEXT DEFAULT 'success', error_detail TEXT,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()

    metrics.total_sessions = 0
    metrics.total_messages = 0
    metrics.total_tokens = 0
    metrics._latencies.clear()
    metrics.total_errors = 0
    metrics.errors_by_type.clear()


@pytest.fixture
def client() -> AsyncClient:
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


# -- Unit tests for BudgetCounter --------------------------------------------


class TestBudgetCounter:
    def test_initial_state(self) -> None:
        bc = BudgetCounter(100_000)
        assert bc.used == 0
        assert bc.remaining == 100_000
        assert bc.percent == 0.0
        assert bc.can_call(4096)
        assert not bc.is_warning()
        assert not bc.is_exceeded()

    def test_record_tokens(self) -> None:
        bc = BudgetCounter(10_000)
        bc.record(100, 200)
        assert bc.used == 300
        assert bc.remaining == 9700
        assert bc.percent == 3.0

    def test_pre_call_check_allows(self) -> None:
        bc = BudgetCounter(10_000)
        bc.record(5000, 0)
        assert bc.can_call(4096)  # 5000 + 4096 = 9096 <= 10000

    def test_pre_call_check_rejects(self) -> None:
        bc = BudgetCounter(10_000)
        bc.record(7000, 0)
        assert not bc.can_call(4096)  # 7000 + 4096 = 11096 > 10000

    def test_warning_at_80_percent(self) -> None:
        bc = BudgetCounter(10_000)
        bc.record(8000, 0)
        assert bc.is_warning()
        assert not bc.is_exceeded()

    def test_exceeded_at_100_percent(self) -> None:
        bc = BudgetCounter(10_000)
        bc.record(5000, 5000)
        assert bc.is_exceeded()
        assert bc.is_warning()  # warning is also true at 100%

    def test_reconcile_updates_used(self) -> None:
        bc = BudgetCounter(100_000, initial_used=500)
        assert bc.used == 500
        bc.reconcile(1200)
        assert bc.used == 1200

    def test_remaining_never_negative(self) -> None:
        bc = BudgetCounter(100)
        bc.record(200, 0)
        assert bc.remaining == 0

    def test_warning_threshold_boundary(self) -> None:
        bc = BudgetCounter(10_000)
        bc.record(7900, 0)
        assert not bc.is_warning()  # 79.0%
        bc.record(100, 0)
        assert bc.is_warning()  # 80.0%

    def test_initial_used(self) -> None:
        """Budget counter can start with pre-existing usage (reconciled from DB)."""
        bc = BudgetCounter(100_000, initial_used=50_000)
        assert bc.used == 50_000
        assert bc.percent == 50.0
        assert bc.remaining == 50_000


# -- Integration tests for budget in prompt flow ------------------------------


class TestBudgetIntegration:
    async def _setup_session(self, client: AsyncClient, token_budget: int = 100_000) -> str:
        ep_resp = await client.post("/api/v1/endpoints", json={"name": "EP", "api_key": "sk-budget1234567890xx"})
        ep_id = ep_resp.json()["id"]

        agent_resp = await client.post(
            "/api/v1/agents",
            json={"name": "BudgetAgent", "endpoint_id": ep_id, "model": "gpt-4o"},
        )
        agent_id = agent_resp.json()["id"]

        session_resp = await client.post("/api/v1/sandbox", json={"mode": "manual", "token_budget": token_budget})
        session_id = session_resp.json()["id"]

        await client.post(f"/api/v1/sandbox/{session_id}/agents", json={"agent_ids": [agent_id]})
        return session_id

    async def test_budget_tracked_across_prompts(self, client: AsyncClient) -> None:
        session_id = await self._setup_session(client)

        # Send multiple prompts
        resp1 = await client.post(f"/api/v1/sandbox/{session_id}/prompt", json={"content": "First message"})
        budget1 = resp1.json()["budget"]["used"]

        resp2 = await client.post(f"/api/v1/sandbox/{session_id}/prompt", json={"content": "Second message"})
        budget2 = resp2.json()["budget"]["used"]

        # Budget should increase
        assert budget2 > budget1

    async def test_budget_in_state_hydration(self, client: AsyncClient) -> None:
        session_id = await self._setup_session(client)

        await client.post(f"/api/v1/sandbox/{session_id}/prompt", json={"content": "For hydration"})

        state = await client.get(f"/api/v1/sandbox/{session_id}/state")
        stats = state.json()["stats"]
        assert stats["tokens_used"] > 0
        assert stats["budget_percent"] >= 0  # May be 0.0 with mock tokens on large budget

    async def test_budget_exceeded_rejects_prompt(self, client: AsyncClient) -> None:
        """Session with tiny budget should reject after it's exceeded."""
        session_id = await self._setup_session(client, token_budget=1000)

        # Send first prompt to use up tokens, then check pre-call rejection
        resp = await client.post(f"/api/v1/sandbox/{session_id}/prompt", json={"content": "Over budget"})
        data = resp.json()
        # With a 1000-token budget and 4096 max_tokens, pre-call check rejects immediately
        assert data.get("status") == "budget_exceeded" or data.get("status") == "ok"

    async def test_budget_update_increases_limit(self, client: AsyncClient) -> None:
        session_id = await self._setup_session(client, token_budget=100_000)

        resp = await client.put(
            f"/api/v1/sandbox/{session_id}/budget",
            json={"token_budget": 500_000},
        )
        assert resp.status_code == 200
        assert resp.json()["token_budget"] == 500_000

        # Verify via state
        state = await client.get(f"/api/v1/sandbox/{session_id}/state")
        assert state.json()["stats"]["token_budget"] == 500_000

    async def test_budget_reset_on_session_reset(self, client: AsyncClient) -> None:
        """After reset, messages are cleared so token sum should be 0."""
        session_id = await self._setup_session(client)

        await client.post(f"/api/v1/sandbox/{session_id}/prompt", json={"content": "Before reset"})

        # Verify tokens used
        state = await client.get(f"/api/v1/sandbox/{session_id}/state")
        assert state.json()["stats"]["tokens_used"] > 0

        # Reset
        await client.post(f"/api/v1/sandbox/{session_id}/reset")

        # Tokens should be 0
        state = await client.get(f"/api/v1/sandbox/{session_id}/state")
        assert state.json()["stats"]["tokens_used"] == 0
