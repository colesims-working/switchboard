"""Agent CRUD routes, capability tags, templates, and test-in-isolation."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.database import get_db
from backend.endpoints.encryption import decrypt_api_key
from backend.endpoints.providers import get_provider
from backend.repository import AgentRepository, EndpointRepository

log = structlog.get_logger()
router = APIRouter()

# -- Agent templates ----------------------------------------------------------

AGENT_TEMPLATES: dict[str, dict[str, Any]] = {
    "researcher": {
        "name": "Researcher",
        "system_prompt": (
            "You are a meticulous researcher. Your job is to find accurate, "
            "well-sourced information and present it clearly. Always cite your "
            "reasoning and flag uncertainty."
        ),
        "tools": json.dumps(["discover_agents", "call_agent"]),
        "temperature": 0.3,
    },
    "editor": {
        "name": "Editor",
        "system_prompt": (
            "You are a sharp editor. Your job is to review text for clarity, "
            "correctness, and conciseness. Suggest specific improvements and "
            "explain your reasoning."
        ),
        "tools": json.dumps([]),
        "temperature": 0.4,
    },
    "planner": {
        "name": "Planner",
        "system_prompt": (
            "You are a strategic planner. Your job is to break down complex "
            "problems into actionable steps, identify dependencies, and propose "
            "realistic timelines. Think step by step."
        ),
        "tools": json.dumps(["discover_agents", "call_agent"]),
        "temperature": 0.5,
    },
    "critic": {
        "name": "Critic",
        "system_prompt": (
            "You are a constructive critic. Your job is to find weaknesses in "
            "arguments, identify blind spots, and push for stronger reasoning. "
            "Be direct but fair."
        ),
        "tools": json.dumps([]),
        "temperature": 0.6,
    },
    "custom": {
        "name": "",
        "system_prompt": "You are a helpful assistant. Your job is to...",
        "tools": json.dumps([]),
        "temperature": 0.7,
    },
}


# -- Pydantic schemas --------------------------------------------------------


class AgentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    endpoint_id: str
    model: str = Field(..., min_length=1)
    system_prompt: str = Field(default="You are a helpful assistant. Your job is to...")
    tools: list[str] = Field(default_factory=list)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=1, le=128000)
    capabilities: list[str] = Field(default_factory=list)
    template: str | None = None


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    endpoint_id: str | None = None
    model: str | None = Field(default=None, min_length=1)
    system_prompt: str | None = None
    tools: list[str] | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=128000)
    capabilities: list[str] | None = None


class AgentOut(BaseModel):
    id: str
    name: str
    endpoint_id: str
    model: str
    system_prompt: str
    tools: list[str]
    temperature: float
    max_tokens: int
    context_strategy: str
    capabilities: list[str]
    created: str
    updated_at: str


class AgentTestRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=10240)
    max_tokens: int | None = Field(default=None, ge=1, le=128000)


class AgentTestResponse(BaseModel):
    response: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    effective_system_prompt: str


class AgentDiscoverOut(BaseModel):
    name: str
    capabilities: list[str]
    model: str


class TemplateOut(BaseModel):
    id: str
    name: str
    system_prompt: str
    tools: list[str]
    temperature: float


# -- Helpers ------------------------------------------------------------------


async def _get_capabilities(db: Any, agent_id: str) -> list[str]:
    """Fetch capability tags for an agent."""
    cursor = await db.execute("SELECT tag FROM capabilities WHERE agent_id = ? ORDER BY tag", (agent_id,))
    rows = await cursor.fetchall()
    return [row[0] for row in rows]


async def _set_capabilities(db: Any, agent_id: str, tags: list[str]) -> None:
    """Replace all capability tags for an agent."""
    await db.execute("DELETE FROM capabilities WHERE agent_id = ?", (agent_id,))
    for tag in tags:
        await db.execute("INSERT INTO capabilities (agent_id, tag) VALUES (?, ?)", (agent_id, tag.strip().lower()))
    await db.commit()


async def _row_to_out(row: dict[str, Any], db: Any) -> AgentOut:
    """Convert a DB row to the public response model."""
    tools_raw = row.get("tools", "[]") or "[]"
    tools = json.loads(tools_raw) if isinstance(tools_raw, str) else tools_raw
    capabilities = await _get_capabilities(db, row["id"])

    return AgentOut(
        id=row["id"],
        name=row["name"],
        endpoint_id=row["endpoint_id"],
        model=row["model"],
        system_prompt=row.get("system_prompt") or "",
        tools=tools,
        temperature=row.get("temperature", 0.7),
        max_tokens=row.get("max_tokens", 4096),
        context_strategy=row.get("context_strategy", "sliding_window"),
        capabilities=capabilities,
        created=str(row.get("created", "")),
        updated_at=str(row.get("updated_at", "")),
    )


def _demo_gate() -> None:
    """Raise 403 if DEMO_MODE is active."""
    settings = get_settings()
    if settings.demo_mode:
        raise HTTPException(status_code=403, detail="Write operations disabled in Demo Mode")


def _build_effective_system_prompt(agent: dict[str, Any], capabilities: list[str]) -> str:
    """Build the effective system prompt with tool injections."""
    base = agent.get("system_prompt") or ""
    tools_raw = agent.get("tools", "[]") or "[]"
    tools = json.loads(tools_raw) if isinstance(tools_raw, str) else tools_raw

    if "call_agent" in tools or "discover_agents" in tools:
        injection = (
            "\n\nYou are in a sandbox with other agents. "
            "Use `discover_agents` to search by capability, "
            "and `call_agent` to communicate with them."
        )
        return base + injection

    return base


# -- Template route -----------------------------------------------------------


@router.get("/agents/templates", response_model=list[TemplateOut])
async def list_templates() -> list[TemplateOut]:
    """Return available agent templates."""
    result = []
    for tid, t in AGENT_TEMPLATES.items():
        tools_raw = t.get("tools", "[]")
        tools = json.loads(tools_raw) if isinstance(tools_raw, str) else tools_raw
        result.append(
            TemplateOut(
                id=tid,
                name=t["name"] or tid.title(),
                system_prompt=t["system_prompt"],
                tools=tools,
                temperature=t["temperature"],
            )
        )
    return result


# -- Discover route (must come before {agent_id} routes) ---------------------


@router.get("/agents/discover", response_model=list[AgentDiscoverOut])
async def discover_agents(capability: str = Query(..., min_length=1)) -> list[AgentDiscoverOut]:
    """Find agents by capability tag."""
    async with get_db() as db:
        cursor = await db.execute(
            """
            SELECT a.name, a.model, a.id FROM agents a
            INNER JOIN capabilities c ON a.id = c.agent_id
            WHERE c.tag = ?
            ORDER BY a.name
            """,
            (capability.strip().lower(),),
        )
        rows = await cursor.fetchall()
        results = []
        for row in rows:
            caps = await _get_capabilities(db, row[2])
            results.append(AgentDiscoverOut(name=row[0], model=row[1], capabilities=caps))
    return results


# -- CRUD routes --------------------------------------------------------------


@router.post("/agents", response_model=AgentOut, status_code=201)
async def create_agent(body: AgentCreate) -> AgentOut:
    _demo_gate()

    # Apply template defaults if specified
    if body.template and body.template in AGENT_TEMPLATES:
        tmpl = AGENT_TEMPLATES[body.template]
        if body.system_prompt == "You are a helpful assistant. Your job is to...":
            body.system_prompt = tmpl["system_prompt"]
        if not body.tools:
            body.tools = json.loads(tmpl["tools"])
        if body.temperature == 0.7 and tmpl["temperature"] != 0.7:
            body.temperature = tmpl["temperature"]

    agent_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()

    async with get_db() as db:
        # Validate endpoint exists
        ep_repo = EndpointRepository(db)
        endpoint = await ep_repo.get_by_id(body.endpoint_id)
        if not endpoint:
            raise HTTPException(status_code=400, detail="Endpoint not found")

        # Check name uniqueness
        repo = AgentRepository(db)
        existing = await repo.get_by_name(body.name)
        if existing:
            raise HTTPException(status_code=409, detail="Agent name already exists")

        data = {
            "id": agent_id,
            "name": body.name,
            "endpoint_id": body.endpoint_id,
            "model": body.model,
            "system_prompt": body.system_prompt,
            "tools": json.dumps(body.tools),
            "temperature": body.temperature,
            "max_tokens": body.max_tokens,
            "context_strategy": "sliding_window",
            "created": now,
            "updated_at": now,
        }
        await repo.insert(data)

        if body.capabilities:
            await _set_capabilities(db, agent_id, body.capabilities)

        row = await repo.get_by_id(agent_id)
        out = await _row_to_out(row, db)  # type: ignore[arg-type]

    log.info("agent_created", id=agent_id, name=body.name, model=body.model)
    return out


@router.get("/agents", response_model=list[AgentOut])
async def list_agents() -> list[AgentOut]:
    async with get_db() as db:
        repo = AgentRepository(db)
        rows = await repo.get_all()
        return [await _row_to_out(r, db) for r in rows]


@router.get("/agents/{agent_id}", response_model=AgentOut)
async def get_agent(agent_id: str) -> AgentOut:
    async with get_db() as db:
        repo = AgentRepository(db)
        row = await repo.get_by_id(agent_id)
        if not row:
            raise HTTPException(status_code=404, detail="Agent not found")
        return await _row_to_out(row, db)


@router.put("/agents/{agent_id}", response_model=AgentOut)
async def update_agent(agent_id: str, body: AgentUpdate) -> AgentOut:
    _demo_gate()

    async with get_db() as db:
        repo = AgentRepository(db)
        existing = await repo.get_by_id(agent_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Agent not found")

        updates: dict[str, Any] = {"updated_at": datetime.now(UTC).isoformat()}

        if body.name is not None:
            # Check uniqueness if name is changing
            if body.name != existing["name"]:
                dupe = await repo.get_by_name(body.name)
                if dupe:
                    raise HTTPException(status_code=409, detail="Agent name already exists")
            updates["name"] = body.name
        if body.endpoint_id is not None:
            ep_repo = EndpointRepository(db)
            if not await ep_repo.get_by_id(body.endpoint_id):
                raise HTTPException(status_code=400, detail="Endpoint not found")
            updates["endpoint_id"] = body.endpoint_id
        if body.model is not None:
            updates["model"] = body.model
        if body.system_prompt is not None:
            updates["system_prompt"] = body.system_prompt
        if body.tools is not None:
            updates["tools"] = json.dumps(body.tools)
        if body.temperature is not None:
            updates["temperature"] = body.temperature
        if body.max_tokens is not None:
            updates["max_tokens"] = body.max_tokens

        row = await repo.update(agent_id, updates)

        if body.capabilities is not None:
            await _set_capabilities(db, agent_id, body.capabilities)

        out = await _row_to_out(row, db)  # type: ignore[arg-type]

    log.info("agent_updated", id=agent_id)
    return out


@router.delete("/agents/{agent_id}", status_code=204)
async def delete_agent(agent_id: str) -> None:
    _demo_gate()

    async with get_db() as db:
        repo = AgentRepository(db)
        existing = await repo.get_by_id(agent_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Agent not found")

        # Block if agent is in an active sandbox session
        cursor = await db.execute(
            """
            SELECT COUNT(*) FROM sandbox_agents sa
            INNER JOIN sandbox_sessions ss ON sa.session_id = ss.id
            WHERE sa.agent_id = ? AND ss.status = 'active'
            """,
            (agent_id,),
        )
        row = await cursor.fetchone()
        if row and row[0] > 0:
            raise HTTPException(status_code=409, detail="Cannot delete agent in an active sandbox session")

        await repo.delete(agent_id)

    log.info("agent_deleted", id=agent_id)


# -- Test in isolation --------------------------------------------------------


@router.post("/agents/{agent_id}/test", response_model=AgentTestResponse)
async def test_agent(agent_id: str, body: AgentTestRequest) -> AgentTestResponse:
    """Run a single turn against the agent and return the result. No session persisted."""
    settings = get_settings()

    async with get_db() as db:
        repo = AgentRepository(db)
        agent = await repo.get_by_id(agent_id)
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")

        # Get endpoint and decrypt API key
        ep_repo = EndpointRepository(db)
        endpoint = await ep_repo.get_by_id(agent["endpoint_id"])
        if not endpoint:
            raise HTTPException(status_code=400, detail="Agent's endpoint not found")

        capabilities = await _get_capabilities(db, agent_id)

    api_key_enc = endpoint.get("api_key_enc", "")
    if not api_key_enc:
        raise HTTPException(status_code=400, detail="Endpoint has no API key configured")

    try:
        fernet = settings.get_fernet()
        api_key = decrypt_api_key(api_key_enc, fernet)
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Failed to decrypt API key") from exc

    effective_prompt = _build_effective_system_prompt(agent, capabilities)
    max_tokens = body.max_tokens or agent.get("max_tokens", 4096)

    messages: list[dict[str, str]] = [
        {"role": "system", "content": effective_prompt},
        {"role": "user", "content": body.prompt},
    ]

    provider = get_provider(test_mode=settings.test_mode)

    start = time.time()
    try:
        stream = await provider.complete(
            messages=messages,
            model=agent["model"],
            stream=True,
            max_tokens=max_tokens,
            temperature=agent.get("temperature", 0.7),
            api_key=api_key,
        )
        chunks: list[str] = []
        async for chunk in stream:
            chunks.append(chunk)
        response_text = "".join(chunks).strip()
    except Exception as exc:
        log.warning("agent_test_failed", agent_id=agent_id, error=str(exc))
        raise HTTPException(status_code=502, detail=f"LLM call failed: {exc}") from exc

    latency_ms = round((time.time() - start) * 1000, 1)

    # Token counting
    tokens_in = provider.count_tokens(effective_prompt + body.prompt, agent["model"])
    tokens_out = provider.count_tokens(response_text, agent["model"])

    log.info("agent_tested", agent_id=agent_id, tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency_ms)

    return AgentTestResponse(
        response=response_text,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        latency_ms=latency_ms,
        effective_system_prompt=effective_prompt,
    )
