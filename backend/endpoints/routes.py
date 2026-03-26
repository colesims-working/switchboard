"""Endpoint CRUD routes + test connection."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.database import get_db
from backend.endpoints.encryption import decrypt_api_key, encrypt_api_key, redact_api_key
from backend.endpoints.providers import get_provider
from backend.repository import EndpointRepository

log = structlog.get_logger()
router = APIRouter()


# -- Pydantic schemas --------------------------------------------------------


class EndpointCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    provider: str = Field(default="openai", max_length=50)
    base_url: str | None = None
    api_key: str = Field(..., min_length=1)
    extra_config: dict[str, Any] | None = None


class EndpointUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    provider: str | None = Field(default=None, max_length=50)
    base_url: str | None = None
    api_key: str | None = None
    extra_config: dict[str, Any] | None = None


class EndpointOut(BaseModel):
    id: str
    name: str
    provider: str
    base_url: str | None
    api_key_preview: str
    models: list[str]
    extra_config: dict[str, Any] | None
    created: str
    updated_at: str


# -- Helpers ------------------------------------------------------------------


def _row_to_out(row: dict[str, Any], fernet: Any) -> EndpointOut:
    """Convert a DB row to the public response model."""
    api_key_enc = row.get("api_key_enc", "")
    if api_key_enc:
        try:
            plain_key = decrypt_api_key(api_key_enc, fernet)
            preview = redact_api_key(plain_key)
        except Exception:
            preview = "****"
    else:
        preview = "****"

    models_raw = row.get("models", "[]") or "[]"
    models = json.loads(models_raw) if isinstance(models_raw, str) else models_raw

    extra_raw = row.get("extra_config")
    extra = json.loads(extra_raw) if isinstance(extra_raw, str) and extra_raw else None

    return EndpointOut(
        id=row["id"],
        name=row["name"],
        provider=row["provider"],
        base_url=row.get("base_url"),
        api_key_preview=preview,
        models=models,
        extra_config=extra,
        created=str(row.get("created", "")),
        updated_at=str(row.get("updated_at", "")),
    )


def _demo_gate() -> None:
    """Raise 403 if DEMO_MODE is active."""
    settings = get_settings()
    if settings.demo_mode:
        raise HTTPException(status_code=403, detail="Write operations disabled in Demo Mode")


# -- CRUD routes --------------------------------------------------------------


@router.post("/endpoints", response_model=EndpointOut, status_code=201)
async def create_endpoint(body: EndpointCreate) -> EndpointOut:
    _demo_gate()
    settings = get_settings()
    fernet = settings.get_fernet()
    endpoint_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()

    data = {
        "id": endpoint_id,
        "name": body.name,
        "provider": body.provider,
        "base_url": body.base_url,
        "api_key_enc": encrypt_api_key(body.api_key, fernet),
        "extra_config": json.dumps(body.extra_config) if body.extra_config else None,
        "models": "[]",
        "created": now,
        "updated_at": now,
    }

    async with get_db() as db:
        repo = EndpointRepository(db)
        await repo.insert(data)
        row = await repo.get_by_id(endpoint_id)

    log.info("endpoint_created", id=endpoint_id, name=body.name, provider=body.provider)
    return _row_to_out(row, fernet)  # type: ignore[arg-type]


@router.get("/endpoints", response_model=list[EndpointOut])
async def list_endpoints() -> list[EndpointOut]:
    settings = get_settings()
    fernet = settings.get_fernet()
    async with get_db() as db:
        repo = EndpointRepository(db)
        rows = await repo.get_all()
    return [_row_to_out(r, fernet) for r in rows]


@router.get("/endpoints/{endpoint_id}", response_model=EndpointOut)
async def get_endpoint(endpoint_id: str) -> EndpointOut:
    settings = get_settings()
    fernet = settings.get_fernet()
    async with get_db() as db:
        repo = EndpointRepository(db)
        row = await repo.get_by_id(endpoint_id)
    if not row:
        raise HTTPException(status_code=404, detail="Endpoint not found")
    return _row_to_out(row, fernet)


@router.put("/endpoints/{endpoint_id}", response_model=EndpointOut)
async def update_endpoint(endpoint_id: str, body: EndpointUpdate) -> EndpointOut:
    _demo_gate()
    settings = get_settings()
    fernet = settings.get_fernet()

    async with get_db() as db:
        repo = EndpointRepository(db)
        existing = await repo.get_by_id(endpoint_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Endpoint not found")

        updates: dict[str, Any] = {"updated_at": datetime.now(UTC).isoformat()}
        if body.name is not None:
            updates["name"] = body.name
        if body.provider is not None:
            updates["provider"] = body.provider
        if body.base_url is not None:
            updates["base_url"] = body.base_url
        if body.api_key is not None:
            updates["api_key_enc"] = encrypt_api_key(body.api_key, fernet)
        if body.extra_config is not None:
            updates["extra_config"] = json.dumps(body.extra_config)

        row = await repo.update(endpoint_id, updates)

    log.info("endpoint_updated", id=endpoint_id)
    return _row_to_out(row, fernet)  # type: ignore[arg-type]


@router.delete("/endpoints/{endpoint_id}", status_code=204)
async def delete_endpoint(endpoint_id: str) -> None:
    _demo_gate()
    async with get_db() as db:
        repo = EndpointRepository(db)
        existing = await repo.get_by_id(endpoint_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Endpoint not found")

        # Check if any agents reference this endpoint
        cursor = await db.execute("SELECT COUNT(*) FROM agents WHERE endpoint_id = ?", (endpoint_id,))
        row = await cursor.fetchone()
        if row and row[0] > 0:
            raise HTTPException(status_code=409, detail="Cannot delete endpoint referenced by agents")

        await repo.delete(endpoint_id)
    log.info("endpoint_deleted", id=endpoint_id)


@router.post("/endpoints/{endpoint_id}/test")
async def test_endpoint(endpoint_id: str) -> dict[str, Any]:
    """Test connection to an endpoint and fetch available models."""
    settings = get_settings()
    fernet = settings.get_fernet()

    async with get_db() as db:
        repo = EndpointRepository(db)
        row = await repo.get_by_id(endpoint_id)

    if not row:
        raise HTTPException(status_code=404, detail="Endpoint not found")

    api_key_enc = row.get("api_key_enc", "")
    if not api_key_enc:
        raise HTTPException(status_code=400, detail="No API key configured")

    try:
        api_key = decrypt_api_key(api_key_enc, fernet)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Failed to decrypt API key") from exc

    provider = get_provider(test_mode=settings.test_mode)
    base_url = row.get("base_url")

    try:
        models = await provider.list_models(api_key, base_url)
    except Exception as exc:
        log.warning("endpoint_test_failed", id=endpoint_id, error=str(exc))
        raise HTTPException(status_code=502, detail=f"Connection failed: {exc}") from exc

    # Persist discovered models
    async with get_db() as db:
        repo = EndpointRepository(db)
        await repo.update(
            endpoint_id,
            {
                "models": json.dumps(models),
                "updated_at": datetime.now(UTC).isoformat(),
            },
        )

    log.info("endpoint_tested", id=endpoint_id, models_count=len(models))
    return {"status": "ok", "models": models}
