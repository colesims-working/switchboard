"""Tests for sandbox session routes: CRUD, agent management, prompt flow, state hydration."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from backend.database import get_db, init_db
from backend.main import app
from backend.sandbox.orchestrator import metrics


@pytest.fixture(autouse=True)
async def _setup_db(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use a fresh temp-file database for each test."""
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

    # Reset metrics between tests
    metrics.total_sessions = 0
    metrics.total_messages = 0
    metrics.total_tokens = 0
    metrics._latencies.clear()
    metrics.total_errors = 0
    metrics.errors_by_type.clear()
    metrics.active_ws_connections = 0


@pytest.fixture
def client() -> AsyncClient:
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


async def _create_endpoint(client: AsyncClient) -> str:
    resp = await client.post("/api/v1/endpoints", json={"name": "TestEP", "api_key": "sk-test1234567890abcdef"})
    assert resp.status_code == 201
    return resp.json()["id"]


async def _create_agent(client: AsyncClient, ep_id: str, name: str = "Agent1", **kw: Any) -> str:
    payload: dict[str, Any] = {"name": name, "endpoint_id": ep_id, "model": "gpt-4o", **kw}
    resp = await client.post("/api/v1/agents", json=payload)
    assert resp.status_code == 201
    return resp.json()["id"]


async def _create_session_with_agents(
    client: AsyncClient, mode: str = "manual", agent_count: int = 1, **kw: Any
) -> tuple[str, list[str]]:
    """Helper: create endpoint, agents, session, and add agents."""
    ep_id = await _create_endpoint(client)
    agent_ids = []
    for i in range(agent_count):
        aid = await _create_agent(
            client,
            ep_id,
            name=f"Agent{i + 1}",
            system_prompt=f"You are Agent{i + 1}.",
        )
        agent_ids.append(aid)

    resp = await client.post("/api/v1/sandbox", json={"mode": mode, **kw})
    assert resp.status_code == 201
    session_id = resp.json()["id"]

    await client.post(f"/api/v1/sandbox/{session_id}/agents", json={"agent_ids": agent_ids})
    return session_id, agent_ids


# -- Session CRUD tests -------------------------------------------------------


class TestSessionCRUD:
    async def test_create_session(self, client: AsyncClient) -> None:
        resp = await client.post("/api/v1/sandbox", json={"name": "Test Session", "mode": "manual"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Test Session"
        assert data["mode"] == "manual"
        assert data["status"] == "active"
        assert data["token_budget"] == 100_000

    async def test_create_session_auto_alternate(self, client: AsyncClient) -> None:
        resp = await client.post("/api/v1/sandbox", json={"mode": "auto_alternate"})
        assert resp.status_code == 201
        assert resp.json()["mode"] == "auto_alternate"

    async def test_list_sessions(self, client: AsyncClient) -> None:
        await client.post("/api/v1/sandbox", json={})
        await client.post("/api/v1/sandbox", json={})
        resp = await client.get("/api/v1/sandbox")
        assert resp.status_code == 200
        assert len(resp.json()) == 2

    async def test_get_session(self, client: AsyncClient) -> None:
        create_resp = await client.post("/api/v1/sandbox", json={"name": "Get Me"})
        sid = create_resp.json()["id"]
        resp = await client.get(f"/api/v1/sandbox/{sid}")
        assert resp.status_code == 200
        assert resp.json()["name"] == "Get Me"

    async def test_get_session_not_found(self, client: AsyncClient) -> None:
        resp = await client.get("/api/v1/sandbox/nonexistent")
        assert resp.status_code == 404


# -- Agent management tests ---------------------------------------------------


class TestAgentManagement:
    async def test_add_agents(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        a1 = await _create_agent(client, ep_id, name="A1")
        a2 = await _create_agent(client, ep_id, name="A2")

        resp = await client.post("/api/v1/sandbox", json={})
        sid = resp.json()["id"]

        resp = await client.post(f"/api/v1/sandbox/{sid}/agents", json={"agent_ids": [a1, a2]})
        assert resp.status_code == 201
        assert len(resp.json()["added"]) == 2

    async def test_add_agents_with_positions(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        a1 = await _create_agent(client, ep_id, name="Pos1")

        resp = await client.post("/api/v1/sandbox", json={})
        sid = resp.json()["id"]

        resp = await client.post(
            f"/api/v1/sandbox/{sid}/agents",
            json={"agent_ids": [a1], "positions": {a1: {"x": 100.0, "y": 200.0}}},
        )
        assert resp.status_code == 201

        # Verify position in state
        state = await client.get(f"/api/v1/sandbox/{sid}/state")
        agent = state.json()["agents"][0]
        assert agent["position_x"] == 100.0
        assert agent["position_y"] == 200.0

    async def test_add_duplicate_agent_skipped(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        a1 = await _create_agent(client, ep_id, name="Dup")

        resp = await client.post("/api/v1/sandbox", json={})
        sid = resp.json()["id"]

        await client.post(f"/api/v1/sandbox/{sid}/agents", json={"agent_ids": [a1]})
        resp = await client.post(f"/api/v1/sandbox/{sid}/agents", json={"agent_ids": [a1]})
        assert resp.status_code == 201
        assert len(resp.json()["added"]) == 0  # duplicate skipped

    async def test_remove_agent(self, client: AsyncClient) -> None:
        session_id, agent_ids = await _create_session_with_agents(client)
        resp = await client.delete(f"/api/v1/sandbox/{session_id}/agents/{agent_ids[0]}")
        assert resp.status_code == 204

    async def test_remove_agent_not_in_session(self, client: AsyncClient) -> None:
        resp = await client.post("/api/v1/sandbox", json={})
        sid = resp.json()["id"]
        resp = await client.delete(f"/api/v1/sandbox/{sid}/agents/nonexistent")
        assert resp.status_code == 404

    async def test_max_agents_enforced(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        agent_ids = []
        for i in range(11):
            aid = await _create_agent(client, ep_id, name=f"MaxAgent{i}")
            agent_ids.append(aid)

        resp = await client.post("/api/v1/sandbox", json={})
        sid = resp.json()["id"]

        resp = await client.post(f"/api/v1/sandbox/{sid}/agents", json={"agent_ids": agent_ids})
        assert resp.status_code == 400
        assert "Maximum" in resp.json()["detail"]


# -- Manual prompt flow tests -------------------------------------------------


class TestManualPrompt:
    async def test_basic_prompt(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)
        resp = await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Hello agent!"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["response"] != ""
        assert data["agent"] == "Agent1"
        assert data["tokens_in"] > 0
        assert data["tokens_out"] > 0

    async def test_prompt_to_specific_agent(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client, agent_count=2)
        resp = await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Hi Agent2", "to_agent": "Agent2"},
        )
        assert resp.status_code == 200
        assert resp.json()["agent"] == "Agent2"

    async def test_prompt_no_agents(self, client: AsyncClient) -> None:
        resp = await client.post("/api/v1/sandbox", json={})
        sid = resp.json()["id"]
        resp = await client.post(f"/api/v1/sandbox/{sid}/prompt", json={"content": "Hello"})
        assert resp.status_code == 400
        assert "No agents" in resp.json()["detail"]

    async def test_prompt_session_not_found(self, client: AsyncClient) -> None:
        resp = await client.post("/api/v1/sandbox/nonexistent/prompt", json={"content": "Hello"})
        assert resp.status_code == 404

    async def test_prompt_budget_in_response(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)
        resp = await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Hello"},
        )
        data = resp.json()
        assert "budget" in data
        assert "used" in data["budget"]
        assert "percent" in data["budget"]


# -- Auto-alternate tests -----------------------------------------------------


class TestAutoAlternate:
    async def test_auto_alternate_basic(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client, mode="auto_alternate", agent_count=2)
        resp = await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Debate: Is remote work better?", "max_rounds": 3},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["mode"] == "auto_alternate"
        assert data["rounds_completed"] >= 1
        assert len(data["results"]) >= 1
        # Should alternate between agents
        if len(data["results"]) >= 2:
            assert data["results"][0]["agent"] != data["results"][1]["agent"]

    async def test_auto_alternate_requires_two_agents(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client, mode="auto_alternate", agent_count=1)
        resp = await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Debate this"},
        )
        assert resp.status_code == 400
        assert "at least 2" in resp.json()["detail"]


# -- Spontaneous mode tests ---------------------------------------------------


class TestSpontaneousMode:
    async def test_spontaneous_basic(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client, mode="spontaneous", agent_count=3)
        resp = await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Let's discuss AI safety", "max_turns": 3},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["mode"] == "spontaneous"
        assert data["turns_completed"] >= 1
        # Each result should have selection method
        for r in data["results"]:
            assert r["selection_method"] in ("llm_selector", "weighted_random")

    async def test_spontaneous_requires_two_agents(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client, mode="spontaneous", agent_count=1)
        resp = await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Talk among yourselves"},
        )
        assert resp.status_code == 400


# -- Stop, Reset, State -------------------------------------------------------


class TestStopResetState:
    async def test_stop_session(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)
        resp = await client.post(f"/api/v1/sandbox/{session_id}/stop")
        assert resp.status_code == 200
        assert resp.json()["status"] == "stopped"

        # Session should be paused
        session = await client.get(f"/api/v1/sandbox/{session_id}")
        assert session.json()["status"] == "paused"

    async def test_reset_clears_messages_keeps_agents(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)

        # Send a prompt to create messages
        await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Hello"},
        )

        # Verify messages exist
        msgs = await client.get(f"/api/v1/sandbox/{session_id}/messages")
        assert len(msgs.json()) > 0

        # Reset
        resp = await client.post(f"/api/v1/sandbox/{session_id}/reset")
        assert resp.status_code == 200

        # Messages cleared
        msgs = await client.get(f"/api/v1/sandbox/{session_id}/messages")
        assert len(msgs.json()) == 0

        # Agents still there
        session = await client.get(f"/api/v1/sandbox/{session_id}")
        assert len(session.json()["agents"]) == 1

        # Status reset to active
        assert session.json()["status"] == "active"

    async def test_state_hydration(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)

        # Send a prompt
        await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Hello for hydration"},
        )

        resp = await client.get(f"/api/v1/sandbox/{session_id}/state")
        assert resp.status_code == 200
        data = resp.json()

        assert "session" in data
        assert "agents" in data
        assert "messages" in data
        assert "stats" in data
        assert len(data["agents"]) == 1
        assert len(data["messages"]) >= 1
        assert data["stats"]["total_messages"] >= 1
        assert data["stats"]["tokens_used"] >= 0
        assert "budget_percent" in data["stats"]

    async def test_messages_endpoint(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)
        await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Test message log"},
        )
        resp = await client.get(f"/api/v1/sandbox/{session_id}/messages")
        assert resp.status_code == 200
        messages = resp.json()
        assert len(messages) >= 2  # user + agent response


# -- Budget update tests ------------------------------------------------------


class TestBudgetUpdate:
    async def test_update_budget(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)
        resp = await client.put(
            f"/api/v1/sandbox/{session_id}/budget",
            json={"token_budget": 200_000},
        )
        assert resp.status_code == 200
        assert resp.json()["token_budget"] == 200_000

    async def test_update_budget_reactivates_paused_session(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client, token_budget=1000)

        # Stop the session (simulating budget pause)
        await client.post(f"/api/v1/sandbox/{session_id}/stop")

        # Increase budget → should reactivate
        resp = await client.put(
            f"/api/v1/sandbox/{session_id}/budget",
            json={"token_budget": 500_000},
        )
        assert resp.status_code == 200

        session = await client.get(f"/api/v1/sandbox/{session_id}")
        assert session.json()["status"] == "active"


# -- Metrics and features tests -----------------------------------------------


class TestMetricsAndFeatures:
    async def test_metrics_endpoint(self, client: AsyncClient) -> None:
        resp = await client.get("/api/v1/metrics")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_sessions" in data
        assert "total_messages" in data
        assert "total_tokens" in data
        assert "avg_latency_ms" in data
        assert "error_rate" in data
        assert "errors_by_type" in data
        assert "active_ws_connections" in data

    async def test_metrics_updated_after_prompt(self, client: AsyncClient) -> None:
        session_id, _ = await _create_session_with_agents(client)
        await client.post(
            f"/api/v1/sandbox/{session_id}/prompt",
            json={"content": "Hello for metrics"},
        )
        resp = await client.get("/api/v1/metrics")
        data = resp.json()
        assert data["total_sessions"] >= 1
        assert data["total_messages"] >= 1
        assert data["total_tokens"] > 0

    async def test_features_endpoint(self, client: AsyncClient) -> None:
        resp = await client.get("/api/v1/features")
        assert resp.status_code == 200
        data = resp.json()
        assert data["enable_spontaneous"] is True
        assert data["enable_auto_mode"] is False


# -- Demo mode gate -----------------------------------------------------------


class TestDemoModeGate:
    async def test_create_session_blocked(self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "true")
        resp = await client.post("/api/v1/sandbox", json={})
        assert resp.status_code == 403

    async def test_list_sessions_allowed(self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "true")
        resp = await client.get("/api/v1/sandbox")
        assert resp.status_code == 200
