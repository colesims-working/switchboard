"""Tests for agent CRUD routes, capability tags, templates, and test-in-isolation."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from backend.database import get_db, init_db
from backend.main import app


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
        await db.execute("""
            CREATE TABLE IF NOT EXISTS agents (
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
        await db.execute("""
            CREATE TABLE IF NOT EXISTS capabilities (
                agent_id    TEXT REFERENCES agents(id) ON DELETE CASCADE,
                tag         TEXT NOT NULL,
                PRIMARY KEY (agent_id, tag)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sandbox_sessions (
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
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sandbox_agents (
                session_id  TEXT REFERENCES sandbox_sessions(id) ON DELETE CASCADE,
                agent_id    TEXT REFERENCES agents(id) ON DELETE CASCADE,
                position_x  REAL,
                position_y  REAL,
                PRIMARY KEY (session_id, agent_id)
            )
        """)
        await db.commit()


@pytest.fixture
def client() -> AsyncClient:
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


async def _create_endpoint(client: AsyncClient) -> str:
    """Helper: create an endpoint and return its ID."""
    resp = await client.post(
        "/api/v1/endpoints",
        json={"name": "Test OpenAI", "api_key": "sk-test1234567890abcdef"},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


async def _create_agent(client: AsyncClient, endpoint_id: str, **overrides: Any) -> dict[str, Any]:
    """Helper: create an agent with defaults and return the response data."""
    payload: dict[str, Any] = {
        "name": overrides.pop("name", "TestAgent"),
        "endpoint_id": endpoint_id,
        "model": "gpt-4o",
        "system_prompt": "You are a test agent.",
        **overrides,
    }
    resp = await client.post("/api/v1/agents", json=payload)
    assert resp.status_code == 201
    return resp.json()


class TestAgentCRUD:
    async def test_create_agent(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        data = await _create_agent(client, ep_id)
        assert data["name"] == "TestAgent"
        assert data["model"] == "gpt-4o"
        assert data["endpoint_id"] == ep_id
        assert data["temperature"] == 0.7
        assert data["max_tokens"] == 4096
        assert data["context_strategy"] == "sliding_window"

    async def test_create_agent_duplicate_name(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        await _create_agent(client, ep_id, name="UniqueAgent")
        resp = await client.post(
            "/api/v1/agents",
            json={"name": "UniqueAgent", "endpoint_id": ep_id, "model": "gpt-4o"},
        )
        assert resp.status_code == 409

    async def test_create_agent_invalid_endpoint(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/agents",
            json={"name": "Bad", "endpoint_id": "nonexistent", "model": "gpt-4o"},
        )
        assert resp.status_code == 400

    async def test_list_agents(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        await _create_agent(client, ep_id, name="Agent1")
        await _create_agent(client, ep_id, name="Agent2")
        resp = await client.get("/api/v1/agents")
        assert resp.status_code == 200
        assert len(resp.json()) == 2

    async def test_get_agent(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        created = await _create_agent(client, ep_id)
        resp = await client.get(f"/api/v1/agents/{created['id']}")
        assert resp.status_code == 200
        assert resp.json()["name"] == "TestAgent"

    async def test_get_agent_not_found(self, client: AsyncClient) -> None:
        resp = await client.get("/api/v1/agents/nonexistent")
        assert resp.status_code == 404

    async def test_update_agent(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        created = await _create_agent(client, ep_id)
        resp = await client.put(
            f"/api/v1/agents/{created['id']}",
            json={"name": "Updated", "temperature": 0.9},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Updated"
        assert data["temperature"] == 0.9

    async def test_update_agent_duplicate_name(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        await _create_agent(client, ep_id, name="First")
        second = await _create_agent(client, ep_id, name="Second")
        resp = await client.put(f"/api/v1/agents/{second['id']}", json={"name": "First"})
        assert resp.status_code == 409

    async def test_update_agent_not_found(self, client: AsyncClient) -> None:
        resp = await client.put("/api/v1/agents/nonexistent", json={"name": "X"})
        assert resp.status_code == 404

    async def test_delete_agent(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        created = await _create_agent(client, ep_id)
        resp = await client.delete(f"/api/v1/agents/{created['id']}")
        assert resp.status_code == 204
        # Verify gone
        resp = await client.get(f"/api/v1/agents/{created['id']}")
        assert resp.status_code == 404

    async def test_delete_agent_not_found(self, client: AsyncClient) -> None:
        resp = await client.delete("/api/v1/agents/nonexistent")
        assert resp.status_code == 404


class TestCapabilityTags:
    async def test_create_with_capabilities(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        data = await _create_agent(client, ep_id, capabilities=["research", "analysis"])
        assert sorted(data["capabilities"]) == ["analysis", "research"]

    async def test_update_capabilities(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        created = await _create_agent(client, ep_id, capabilities=["old"])
        resp = await client.put(
            f"/api/v1/agents/{created['id']}",
            json={"capabilities": ["new1", "new2"]},
        )
        assert resp.status_code == 200
        assert sorted(resp.json()["capabilities"]) == ["new1", "new2"]

    async def test_discover_by_capability(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        await _create_agent(client, ep_id, name="Researcher1", capabilities=["research"])
        await _create_agent(client, ep_id, name="Editor1", capabilities=["editing"])
        await _create_agent(client, ep_id, name="Researcher2", capabilities=["research", "analysis"])

        resp = await client.get("/api/v1/agents/discover", params={"capability": "research"})
        assert resp.status_code == 200
        names = [a["name"] for a in resp.json()]
        assert "Researcher1" in names
        assert "Researcher2" in names
        assert "Editor1" not in names

    async def test_discover_case_insensitive(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        await _create_agent(client, ep_id, capabilities=["Research"])
        resp = await client.get("/api/v1/agents/discover", params={"capability": "research"})
        assert resp.status_code == 200
        assert len(resp.json()) == 1


class TestAgentTemplates:
    async def test_list_templates(self, client: AsyncClient) -> None:
        resp = await client.get("/api/v1/agents/templates")
        assert resp.status_code == 200
        data = resp.json()
        template_ids = [t["id"] for t in data]
        assert "researcher" in template_ids
        assert "editor" in template_ids
        assert "planner" in template_ids
        assert "critic" in template_ids
        assert "custom" in template_ids

    async def test_create_from_template(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        resp = await client.post(
            "/api/v1/agents",
            json={
                "name": "MyResearcher",
                "endpoint_id": ep_id,
                "model": "gpt-4o",
                "template": "researcher",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "meticulous researcher" in data["system_prompt"]
        assert data["temperature"] == 0.3
        assert "discover_agents" in data["tools"]

    async def test_template_overrides(self, client: AsyncClient) -> None:
        """User-provided values should override template defaults."""
        ep_id = await _create_endpoint(client)
        resp = await client.post(
            "/api/v1/agents",
            json={
                "name": "CustomResearcher",
                "endpoint_id": ep_id,
                "model": "gpt-4o",
                "template": "researcher",
                "system_prompt": "My custom prompt",
                "temperature": 1.0,
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["system_prompt"] == "My custom prompt"
        assert data["temperature"] == 1.0


class TestAgentTestInIsolation:
    async def test_basic_test(self, client: AsyncClient) -> None:
        """Test agent should return mock response with metrics."""
        ep_id = await _create_endpoint(client)
        agent = await _create_agent(client, ep_id)
        resp = await client.post(
            f"/api/v1/agents/{agent['id']}/test",
            json={"prompt": "Hello, what can you do?"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["response"] != ""
        assert data["tokens_in"] > 0
        assert data["tokens_out"] > 0
        assert data["latency_ms"] >= 0
        assert data["effective_system_prompt"] == "You are a test agent."

    async def test_effective_prompt_with_tools(self, client: AsyncClient) -> None:
        """Agents with call_agent/discover_agents should get injection in effective prompt."""
        ep_id = await _create_endpoint(client)
        agent = await _create_agent(client, ep_id, name="ToolAgent", tools=["call_agent", "discover_agents"])
        resp = await client.post(
            f"/api/v1/agents/{agent['id']}/test",
            json={"prompt": "Find other agents"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "sandbox with other agents" in data["effective_system_prompt"]

    async def test_not_found(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/agents/nonexistent/test",
            json={"prompt": "Hello"},
        )
        assert resp.status_code == 404

    async def test_custom_max_tokens(self, client: AsyncClient) -> None:
        ep_id = await _create_endpoint(client)
        agent = await _create_agent(client, ep_id)
        resp = await client.post(
            f"/api/v1/agents/{agent['id']}/test",
            json={"prompt": "Hello", "max_tokens": 512},
        )
        assert resp.status_code == 200


class TestAgentDemoModeGate:
    async def test_create_blocked(self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "true")
        resp = await client.post(
            "/api/v1/agents",
            json={"name": "Blocked", "endpoint_id": "x", "model": "gpt-4o"},
        )
        assert resp.status_code == 403

    async def test_list_allowed(self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "true")
        resp = await client.get("/api/v1/agents")
        assert resp.status_code == 200
