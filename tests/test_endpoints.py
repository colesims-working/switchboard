"""Tests for endpoint CRUD routes and test connection."""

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

    # Run migration SQL manually for in-memory DB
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
        await db.commit()


@pytest.fixture
def client() -> AsyncClient:
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    return AsyncClient(transport=transport, base_url="http://test")


class TestHealthEndpoint:
    async def test_health(self, client: AsyncClient) -> None:
        resp = await client.get("/api/v1/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["db"] == "connected"
        assert "uptime_s" in data


class TestEndpointCRUD:
    async def test_create_endpoint(self, client: AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/endpoints",
            json={
                "name": "My OpenAI",
                "provider": "openai",
                "api_key": "sk-test1234567890abcdef",
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "My OpenAI"
        assert data["provider"] == "openai"
        assert "sk-t" in data["api_key_preview"]
        assert "cdef" in data["api_key_preview"]
        assert "..." in data["api_key_preview"]
        # Raw key should never appear in response
        assert "sk-test1234567890abcdef" not in str(data)

    async def test_list_endpoints(self, client: AsyncClient) -> None:
        # Create two
        await client.post("/api/v1/endpoints", json={"name": "EP1", "api_key": "sk-key1xxxxxxxxxx"})
        await client.post("/api/v1/endpoints", json={"name": "EP2", "api_key": "sk-key2xxxxxxxxxx"})
        resp = await client.get("/api/v1/endpoints")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2

    async def test_get_endpoint(self, client: AsyncClient) -> None:
        create_resp = await client.post(
            "/api/v1/endpoints",
            json={
                "name": "Test EP",
                "api_key": "sk-gettest12345678",
            },
        )
        ep_id = create_resp.json()["id"]
        resp = await client.get(f"/api/v1/endpoints/{ep_id}")
        assert resp.status_code == 200
        assert resp.json()["name"] == "Test EP"

    async def test_get_endpoint_not_found(self, client: AsyncClient) -> None:
        resp = await client.get("/api/v1/endpoints/nonexistent")
        assert resp.status_code == 404

    async def test_update_endpoint(self, client: AsyncClient) -> None:
        create_resp = await client.post(
            "/api/v1/endpoints",
            json={
                "name": "Original",
                "api_key": "sk-original123456789",
            },
        )
        ep_id = create_resp.json()["id"]
        resp = await client.put(f"/api/v1/endpoints/{ep_id}", json={"name": "Updated"})
        assert resp.status_code == 200
        assert resp.json()["name"] == "Updated"

    async def test_update_endpoint_not_found(self, client: AsyncClient) -> None:
        resp = await client.put("/api/v1/endpoints/nonexistent", json={"name": "X"})
        assert resp.status_code == 404

    async def test_delete_endpoint(self, client: AsyncClient) -> None:
        create_resp = await client.post(
            "/api/v1/endpoints",
            json={
                "name": "ToDelete",
                "api_key": "sk-delete1234567890",
            },
        )
        ep_id = create_resp.json()["id"]
        resp = await client.delete(f"/api/v1/endpoints/{ep_id}")
        assert resp.status_code == 204

        # Verify gone
        resp = await client.get(f"/api/v1/endpoints/{ep_id}")
        assert resp.status_code == 404

    async def test_delete_endpoint_not_found(self, client: AsyncClient) -> None:
        resp = await client.delete("/api/v1/endpoints/nonexistent")
        assert resp.status_code == 404


class TestEndpointTestConnection:
    async def test_test_connection_returns_models(self, client: AsyncClient) -> None:
        """In TEST_MODE, MockLLMProvider returns canned model list."""
        create_resp = await client.post(
            "/api/v1/endpoints",
            json={
                "name": "TestConn",
                "api_key": "sk-testconn12345678",
            },
        )
        ep_id = create_resp.json()["id"]
        resp = await client.post(f"/api/v1/endpoints/{ep_id}/test")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert "gpt-4o" in data["models"]
        assert len(data["models"]) > 0

    async def test_test_connection_not_found(self, client: AsyncClient) -> None:
        resp = await client.post("/api/v1/endpoints/nonexistent/test")
        assert resp.status_code == 404

    async def test_test_connection_persists_models(self, client: AsyncClient) -> None:
        """After test, models should be saved on the endpoint."""
        create_resp = await client.post(
            "/api/v1/endpoints",
            json={
                "name": "PersistModels",
                "api_key": "sk-persist123456789",
            },
        )
        ep_id = create_resp.json()["id"]

        # Initially no models
        get_resp = await client.get(f"/api/v1/endpoints/{ep_id}")
        assert get_resp.json()["models"] == []

        # Test connection
        await client.post(f"/api/v1/endpoints/{ep_id}/test")

        # Now should have models
        get_resp = await client.get(f"/api/v1/endpoints/{ep_id}")
        assert len(get_resp.json()["models"]) > 0


class TestDemoModeGate:
    async def test_create_blocked_in_demo_mode(self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "true")
        resp = await client.post(
            "/api/v1/endpoints",
            json={
                "name": "Blocked",
                "api_key": "sk-blocked123456789",
            },
        )
        assert resp.status_code == 403

    async def test_list_allowed_in_demo_mode(self, client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEMO_MODE", "true")
        resp = await client.get("/api/v1/endpoints")
        assert resp.status_code == 200
