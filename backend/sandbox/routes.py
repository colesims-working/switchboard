"""Sandbox session routes: CRUD, agent management, prompt flow, state hydration."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.agents.routes import _build_effective_system_prompt, _get_capabilities
from backend.agents.runtime import AgentRunError, AgentRunner
from backend.agents.tools import CallGraph
from backend.config import get_settings
from backend.database import get_db
from backend.endpoints.encryption import decrypt_api_key
from backend.endpoints.providers import get_provider
from backend.repository import (
    AgentRepository,
    EndpointRepository,
    MessageRepository,
    SessionRepository,
)
from backend.sandbox.events import EventCallback, event_queues
from backend.sandbox.orchestrator import (
    BudgetCounter,
    TurnContext,
    build_auto_alternate_messages,
    metrics,
    registry,
    select_next_speaker,
)

log = structlog.get_logger()
router = APIRouter()

# Max agents per sandbox (spec: 10)
_MAX_AGENTS_PER_SANDBOX = 10


# -- Pydantic schemas --------------------------------------------------------


class SessionCreate(BaseModel):
    name: str | None = None
    mode: str = Field(default="manual", pattern=r"^(manual|auto_alternate|spontaneous)$")
    token_budget: int = Field(default=100_000, ge=1000, le=10_000_000)
    config: dict[str, Any] | None = None


class SessionOut(BaseModel):
    id: str
    name: str | None
    mode: str
    token_budget: int
    status: str
    agents: list[dict[str, Any]]
    created: str
    updated_at: str


class AddAgentsRequest(BaseModel):
    agent_ids: list[str] = Field(..., min_length=1)
    positions: dict[str, dict[str, float]] | None = None


class PromptRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=10240)
    to_agent: str | None = None
    max_rounds: int = Field(default=10, ge=1, le=100)
    max_turns: int = Field(default=20, ge=1, le=100)


class BudgetUpdate(BaseModel):
    token_budget: int = Field(..., ge=1000, le=10_000_000)


class RetryRequest(BaseModel):
    content: str | None = None


class StateOut(BaseModel):
    session: dict[str, Any]
    agents: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    stats: dict[str, Any]


# -- Helpers ------------------------------------------------------------------


def _demo_gate() -> None:
    settings = get_settings()
    if settings.demo_mode:
        raise HTTPException(status_code=403, detail="Write operations disabled in Demo Mode")


async def _get_session_agents(db: Any, session_id: str) -> list[dict[str, Any]]:
    """Get all agents in a sandbox session with their positions and capabilities."""
    cursor = await db.execute(
        """
        SELECT a.*, sa.position_x, sa.position_y
        FROM agents a
        INNER JOIN sandbox_agents sa ON a.id = sa.agent_id
        WHERE sa.session_id = ?
        ORDER BY a.name
        """,
        (session_id,),
    )
    rows = await cursor.fetchall()
    agents = []
    for row in rows:
        agent = dict(row)
        agent["capabilities"] = await _get_capabilities(db, agent["id"])
        agents.append(agent)
    return agents


async def _get_agent_api_key(db: Any, agent: dict[str, Any]) -> str:
    """Get decrypted API key for an agent's endpoint."""
    settings = get_settings()
    ep_repo = EndpointRepository(db)
    endpoint = await ep_repo.get_by_id(agent["endpoint_id"])
    if not endpoint:
        raise HTTPException(status_code=400, detail=f"Endpoint not found for agent {agent['name']}")
    fernet = settings.get_fernet()
    return decrypt_api_key(endpoint.get("api_key_enc", ""), fernet)


def _session_row_to_out(row: dict[str, Any], agents: list[dict[str, Any]]) -> SessionOut:
    agent_summaries = []
    for a in agents:
        tools_raw = a.get("tools", "[]") or "[]"
        tools = json.loads(tools_raw) if isinstance(tools_raw, str) else tools_raw
        agent_summaries.append(
            {
                "id": a["id"],
                "name": a["name"],
                "model": a["model"],
                "tools": tools,
                "capabilities": a.get("capabilities", []),
                "position_x": a.get("position_x"),
                "position_y": a.get("position_y"),
            }
        )
    return SessionOut(
        id=row["id"],
        name=row.get("name"),
        mode=row.get("mode", "manual"),
        token_budget=row.get("token_budget", 100_000),
        status=row.get("status", "active"),
        agents=agent_summaries,
        created=str(row.get("created", "")),
        updated_at=str(row.get("updated_at", "")),
    )


def _msg_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a message row to a clean dict."""
    return {
        "id": row.get("id"),
        "session_id": row.get("session_id"),
        "request_id": row.get("request_id"),
        "from_type": row.get("from_type"),
        "from_agent": row.get("from_agent"),
        "to_agent": row.get("to_agent"),
        "content": row.get("content"),
        "tokens_in": row.get("tokens_in"),
        "tokens_out": row.get("tokens_out"),
        "latency_ms": row.get("latency_ms"),
        "status": row.get("status"),
        "timestamp": str(row.get("timestamp", "")),
    }


# -- CRUD routes --------------------------------------------------------------


@router.post("/sandbox", response_model=SessionOut, status_code=201)
async def create_session(body: SessionCreate) -> SessionOut:
    _demo_gate()
    session_id = str(uuid.uuid4())
    now = datetime.now(UTC).isoformat()

    async with get_db() as db:
        repo = SessionRepository(db)
        data = {
            "id": session_id,
            "name": body.name or f"Session {now[:10]}",
            "mode": body.mode,
            "config": json.dumps(body.config) if body.config else None,
            "token_budget": body.token_budget,
            "status": "active",
            "created": now,
            "updated_at": now,
        }
        await repo.insert(data)
        row = await repo.get_by_id(session_id)

    metrics.record_session()
    log.info("session_created", id=session_id, mode=body.mode)
    return _session_row_to_out(row, [])  # type: ignore[arg-type]


@router.get("/sandbox", response_model=list[SessionOut])
async def list_sessions() -> list[SessionOut]:
    async with get_db() as db:
        repo = SessionRepository(db)
        rows = await repo.get_all()
        results = []
        for row in rows:
            agents = await _get_session_agents(db, row["id"])
            results.append(_session_row_to_out(row, agents))
    return results


@router.get("/sandbox/{session_id}", response_model=SessionOut)
async def get_session(session_id: str) -> SessionOut:
    async with get_db() as db:
        repo = SessionRepository(db)
        row = await repo.get_by_id(session_id)
        if not row:
            raise HTTPException(status_code=404, detail="Session not found")
        agents = await _get_session_agents(db, session_id)
    return _session_row_to_out(row, agents)


# -- State hydration ----------------------------------------------------------


@router.get("/sandbox/{session_id}/state", response_model=StateOut)
async def get_session_state(session_id: str) -> StateOut:
    """Full graph state for hydration: last 50 messages + stats + positions."""
    async with get_db() as db:
        repo = SessionRepository(db)
        row = await repo.get_by_id(session_id)
        if not row:
            raise HTTPException(status_code=404, detail="Session not found")

        agents = await _get_session_agents(db, session_id)
        msg_repo = MessageRepository(db)
        messages_raw = await msg_repo.get_by_session(session_id, limit=50)
        token_total = await msg_repo.get_token_sum(session_id)

        # Stats
        cursor = await db.execute("SELECT COUNT(*) FROM messages WHERE session_id = ?", (session_id,))
        total_row = await cursor.fetchone()
        total_count = total_row[0] if total_row else 0

        cursor = await db.execute(
            "SELECT AVG(latency_ms) FROM messages WHERE session_id = ? AND latency_ms IS NOT NULL",
            (session_id,),
        )
        avg_row = await cursor.fetchone()
        avg_latency = round(avg_row[0], 1) if avg_row and avg_row[0] else 0.0

    session_dict = dict(row)
    session_dict["created"] = str(session_dict.get("created", ""))
    session_dict["updated_at"] = str(session_dict.get("updated_at", ""))

    agent_dicts = []
    for a in agents:
        tools_raw = a.get("tools", "[]") or "[]"
        tools = json.loads(tools_raw) if isinstance(tools_raw, str) else tools_raw
        agent_dicts.append(
            {
                "id": a["id"],
                "name": a["name"],
                "model": a["model"],
                "system_prompt": a.get("system_prompt", ""),
                "tools": tools,
                "capabilities": a.get("capabilities", []),
                "position_x": a.get("position_x"),
                "position_y": a.get("position_y"),
            }
        )

    return StateOut(
        session=session_dict,
        agents=agent_dicts,
        messages=[_msg_to_dict(m) for m in messages_raw],
        stats={
            "total_messages": total_count,
            "tokens_used": token_total,
            "token_budget": row.get("token_budget", 100_000),
            "budget_percent": round(token_total / max(row.get("token_budget", 100_000), 1) * 100, 1),
            "avg_latency_ms": avg_latency,
        },
    )


# -- Agent management ---------------------------------------------------------


@router.post("/sandbox/{session_id}/agents", status_code=201)
async def add_agents(session_id: str, body: AddAgentsRequest) -> dict[str, Any]:
    _demo_gate()

    async with get_db() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        # Check agent limit
        existing = await _get_session_agents(db, session_id)
        if len(existing) + len(body.agent_ids) > _MAX_AGENTS_PER_SANDBOX:
            raise HTTPException(
                status_code=400,
                detail=f"Maximum {_MAX_AGENTS_PER_SANDBOX} agents per sandbox",
            )

        agent_repo = AgentRepository(db)
        added = []
        for agent_id in body.agent_ids:
            agent = await agent_repo.get_by_id(agent_id)
            if not agent:
                raise HTTPException(status_code=400, detail=f"Agent {agent_id} not found")

            pos = (body.positions or {}).get(agent_id, {})
            pos_x = pos.get("x", 0.0)
            pos_y = pos.get("y", 0.0)

            # Check if already in session
            cursor = await db.execute(
                "SELECT 1 FROM sandbox_agents WHERE session_id = ? AND agent_id = ?",
                (session_id, agent_id),
            )
            if await cursor.fetchone():
                continue  # Skip duplicates

            await db.execute(
                "INSERT INTO sandbox_agents (session_id, agent_id, position_x, position_y) VALUES (?, ?, ?, ?)",
                (session_id, agent_id, pos_x, pos_y),
            )
            added.append(agent_id)

        await db.commit()

    log.info("agents_added", session=session_id, agent_ids=added)
    return {"added": added}


@router.delete("/sandbox/{session_id}/agents/{agent_id}", status_code=204)
async def remove_agent(session_id: str, agent_id: str) -> None:
    _demo_gate()

    async with get_db() as db:
        cursor = await db.execute(
            "DELETE FROM sandbox_agents WHERE session_id = ? AND agent_id = ?",
            (session_id, agent_id),
        )
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Agent not in session")

    log.info("agent_removed", session=session_id, agent_id=agent_id)


# -- Prompt flow --------------------------------------------------------------


@router.post("/sandbox/{session_id}/prompt")
async def send_prompt(session_id: str, body: PromptRequest) -> dict[str, Any]:
    """Send a message to the sandbox. Handles manual, auto-alternate, and spontaneous modes."""
    _demo_gate()
    settings = get_settings()

    async with get_db() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        if session.get("status") != "active":
            raise HTTPException(status_code=400, detail="Session is not active")

        agents = await _get_session_agents(db, session_id)
        if not agents:
            raise HTTPException(status_code=400, detail="No agents in session")

        # Reconcile budget from DB
        msg_repo = MessageRepository(db)
        db_tokens = await msg_repo.get_token_sum(session_id)
        budget = BudgetCounter(session.get("token_budget", 100_000), db_tokens)

        if budget.is_exceeded():
            raise HTTPException(status_code=400, detail="Token budget exceeded")

        # Determine target agent
        mode = session.get("mode", "manual")
        target_agent = None
        if body.to_agent:
            for a in agents:
                if a["name"].lower() == body.to_agent.lower() or a["id"] == body.to_agent:
                    target_agent = a
                    break
            if not target_agent:
                raise HTTPException(status_code=400, detail=f"Agent '{body.to_agent}' not in session")
        else:
            target_agent = agents[0]

        # Get API keys for all agents
        api_keys: dict[str, str] = {}
        for a in agents:
            api_keys[a["id"]] = await _get_agent_api_key(db, a)

        # Record user message
        request_id = f"req_{uuid.uuid4().hex[:8]}"
        user_msg = {
            "session_id": session_id,
            "request_id": request_id,
            "from_type": "user",
            "from_agent": None,
            "to_agent": target_agent["name"],
            "content": body.content,
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": None,
            "status": "success",
        }
        await msg_repo.insert(user_msg)

    # Execute based on mode
    provider = get_provider(test_mode=settings.test_mode)
    callback = EventCallback(session_id) if event_queues.has_listeners(session_id) else None
    ctx = TurnContext(
        session_id=session_id,
        mode=mode,
        agents=agents,
        budget=budget,
        provider=provider,
        callback=callback,
    )
    registry.register(session_id, ctx)

    # Emit message.sent event
    if callback:
        callback.emit_message_sent("user", target_agent["name"], body.content, request_id)

    try:
        if mode == "manual":
            result = await _run_manual_turn(ctx, target_agent, api_keys, session_id, body.content, request_id)
        elif mode == "auto_alternate":
            result = await _run_auto_alternate(
                ctx,
                agents,
                api_keys,
                session_id,
                body.content,
                request_id,
                max_rounds=body.max_rounds,
            )
        elif mode == "spontaneous":
            result = await _run_spontaneous(
                ctx,
                agents,
                api_keys,
                session_id,
                body.content,
                target_agent,
                request_id,
                max_turns=body.max_turns,
            )
        else:
            raise HTTPException(status_code=400, detail=f"Unknown mode: {mode}")
    finally:
        registry.unregister(session_id)

    return result


async def _run_manual_turn(
    ctx: TurnContext,
    agent: dict[str, Any],
    api_keys: dict[str, str],
    session_id: str,
    user_content: str,
    request_id: str,
) -> dict[str, Any]:
    """Manual mode: single agent responds to user prompt."""
    capabilities = agent.get("capabilities", [])
    system_prompt = _build_effective_system_prompt(agent, capabilities)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    cb = ctx.callback if isinstance(ctx.callback, EventCallback) else None

    if not ctx.budget.can_call(agent.get("max_tokens", 4096)):
        return {"status": "budget_exceeded", "tokens_used": ctx.budget.used}

    runner = AgentRunner(provider=ctx.provider, callback=ctx.callback)  # type: ignore[arg-type]
    try:
        result = await runner.run(
            agent=agent,
            messages=messages,
            api_key=api_keys[agent["id"]],
            session_agents=ctx.agents,
            call_graph=CallGraph(),
            request_id=request_id,
        )
    except AgentRunError as exc:
        await _record_error_message(session_id, agent["name"], str(exc), request_id)
        metrics.record_error(type(exc).__name__)
        if cb:
            cb.emit_agent_failed(agent["name"], str(exc), request_id)
        return {"status": "error", "error": str(exc)}

    ctx.budget.record(result.tokens_in, result.tokens_out)

    # Persist agent response
    await _record_agent_message(session_id, agent["name"], result, request_id)
    metrics.record_message(result.tokens_in, result.tokens_out, result.latency_ms)

    # Emit events
    if cb:
        cb.emit_stream_done(agent["name"], request_id)
        cb.emit_message_received(
            agent["name"],
            "user",
            result.response,
            request_id,
            result.latency_ms,
            result.tokens_in,
            result.tokens_out,
        )

    response = {
        "status": "ok",
        "response": result.response,
        "agent": agent["name"],
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
        "latency_ms": result.latency_ms,
        "budget": {"used": ctx.budget.used, "budget": ctx.budget.budget, "percent": ctx.budget.percent},
    }

    if ctx.budget.is_warning():
        response["budget_warning"] = True
        if cb:
            cb.emit_budget_warning(ctx.budget.used, ctx.budget.budget)
    if ctx.budget.is_exceeded():
        response["budget_reached"] = True
        if cb:
            cb.emit_budget_reached(ctx.budget.used, ctx.budget.budget)
        await _pause_session(session_id, "budget_reached")
        if cb:
            cb.emit_session_paused("budget_reached")

    return response


async def _run_auto_alternate(
    ctx: TurnContext,
    agents: list[dict[str, Any]],
    api_keys: dict[str, str],
    session_id: str,
    user_content: str,
    request_id: str,
    max_rounds: int = 10,
) -> dict[str, Any]:
    """Auto-alternate mode (Debate Club): agents take turns responding."""
    if len(agents) < 2:
        raise HTTPException(status_code=400, detail="Auto-alternate requires at least 2 agents")

    agent_a, agent_b = agents[0], agents[1]
    provider = ctx.provider
    cb = ctx.callback if isinstance(ctx.callback, EventCallback) else None
    results_list: list[dict[str, Any]] = []

    # Start with the message history from DB
    all_messages: list[dict[str, Any]] = [
        {"from_type": "user", "from_agent": None, "to_agent": agent_a["name"], "content": user_content}
    ]

    current_agent = agent_a
    next_agent = agent_b

    for round_num in range(1, max_rounds + 1):
        if ctx.is_stopped or ctx.budget.is_exceeded():
            break

        if not ctx.budget.can_call(current_agent.get("max_tokens", 4096)):
            break

        if cb:
            cb.emit_alternate_turn(round_num, max_rounds, current_agent["name"], next_agent["name"])

        system_prompt = _build_effective_system_prompt(current_agent, current_agent.get("capabilities", []))
        messages = build_auto_alternate_messages(
            current_agent["name"],
            all_messages,
            system_prompt,
            [agent_a["name"], agent_b["name"]],
        )

        turn_request_id = f"req_{uuid.uuid4().hex[:8]}"
        runner = AgentRunner(provider=provider, callback=ctx.callback)  # type: ignore[arg-type]

        try:
            result = await runner.run(
                agent=current_agent,
                messages=messages,
                api_key=api_keys[current_agent["id"]],
                session_agents=ctx.agents,
                call_graph=CallGraph(),
                request_id=turn_request_id,
            )
        except AgentRunError as exc:
            await _record_error_message(session_id, current_agent["name"], str(exc), turn_request_id)
            metrics.record_error(type(exc).__name__)
            if cb:
                cb.emit_agent_failed(current_agent["name"], str(exc), turn_request_id)
                cb.emit_session_paused("error")
            break

        ctx.budget.record(result.tokens_in, result.tokens_out)
        await _record_agent_message(session_id, current_agent["name"], result, turn_request_id)
        metrics.record_message(result.tokens_in, result.tokens_out, result.latency_ms)

        if cb:
            cb.emit_stream_done(current_agent["name"], turn_request_id)
            cb.emit_message_received(
                current_agent["name"],
                next_agent["name"],
                result.response,
                turn_request_id,
                result.latency_ms,
                result.tokens_in,
                result.tokens_out,
            )

        all_messages.append(
            {
                "from_type": "agent",
                "from_agent": current_agent["name"],
                "to_agent": next_agent["name"],
                "content": result.response,
            }
        )

        results_list.append(
            {
                "round": round_num,
                "agent": current_agent["name"],
                "response": result.response,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "latency_ms": result.latency_ms,
            }
        )

        # Swap agents
        current_agent, next_agent = next_agent, current_agent

        if ctx.budget.is_exceeded():
            if cb:
                cb.emit_budget_reached(ctx.budget.used, ctx.budget.budget)
                cb.emit_session_paused("budget_reached")
            await _pause_session(session_id, "budget_reached")
            break

    return {
        "status": "ok",
        "mode": "auto_alternate",
        "rounds_completed": len(results_list),
        "results": results_list,
        "budget": {"used": ctx.budget.used, "budget": ctx.budget.budget, "percent": ctx.budget.percent},
    }


async def _run_spontaneous(
    ctx: TurnContext,
    agents: list[dict[str, Any]],
    api_keys: dict[str, str],
    session_id: str,
    user_content: str,
    initial_agent: dict[str, Any],
    request_id: str,
    max_turns: int = 20,
) -> dict[str, Any]:
    """Spontaneous mode: orchestrator selects next speaker after each turn."""
    if len(agents) < 2:
        raise HTTPException(status_code=400, detail="Spontaneous mode requires at least 2 agents")

    provider = ctx.provider
    cb = ctx.callback if isinstance(ctx.callback, EventCallback) else None
    agent_names = [a["name"] for a in agents]
    agent_map = {a["name"]: a for a in agents}
    results_list: list[dict[str, Any]] = []
    message_counts: dict[str, int] = {name: 0 for name in agent_names}

    all_messages: list[dict[str, Any]] = [
        {"from_type": "user", "from_agent": None, "to_agent": initial_agent["name"], "content": user_content}
    ]

    current_agent = initial_agent
    last_speaker: str | None = None

    # Get any API key for the LLM selector call
    first_api_key = api_keys[agents[0]["id"]]

    for turn in range(1, max_turns + 1):
        if ctx.is_stopped or ctx.budget.is_exceeded():
            break

        if not ctx.budget.can_call(current_agent.get("max_tokens", 4096)):
            break

        system_prompt = _build_effective_system_prompt(current_agent, current_agent.get("capabilities", []))

        # Build messages: system prompt + all conversation history
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for msg in all_messages:
            from_agent = msg.get("from_agent")
            from_type = msg.get("from_type", "user")
            content = msg.get("content", "")

            if from_type == "user":
                messages.append({"role": "user", "content": content})
            elif from_agent == current_agent["name"]:
                messages.append({"role": "assistant", "content": content})
            elif from_agent:
                messages.append({"role": "user", "content": f"[{from_agent}]: {content}"})

        turn_request_id = f"req_{uuid.uuid4().hex[:8]}"
        runner = AgentRunner(provider=provider, callback=ctx.callback)  # type: ignore[arg-type]

        try:
            result = await runner.run(
                agent=current_agent,
                messages=messages,
                api_key=api_keys[current_agent["id"]],
                session_agents=ctx.agents,
                call_graph=CallGraph(),
                request_id=turn_request_id,
            )
        except AgentRunError as exc:
            await _record_error_message(session_id, current_agent["name"], str(exc), turn_request_id)
            metrics.record_error(type(exc).__name__)
            if cb:
                cb.emit_agent_failed(current_agent["name"], str(exc), turn_request_id)
                cb.emit_session_paused("error")
            break

        ctx.budget.record(result.tokens_in, result.tokens_out)
        await _record_agent_message(session_id, current_agent["name"], result, turn_request_id)
        metrics.record_message(result.tokens_in, result.tokens_out, result.latency_ms)

        if cb:
            cb.emit_stream_done(current_agent["name"], turn_request_id)
            cb.emit_message_received(
                current_agent["name"],
                "room",
                result.response,
                turn_request_id,
                result.latency_ms,
                result.tokens_in,
                result.tokens_out,
            )

        all_messages.append(
            {
                "from_type": "agent",
                "from_agent": current_agent["name"],
                "to_agent": "room",
                "content": result.response,
            }
        )
        message_counts[current_agent["name"]] = message_counts.get(current_agent["name"], 0) + 1
        last_speaker = current_agent["name"]

        # Select next speaker
        selected_name, method = await select_next_speaker(
            provider, agent_names, all_messages, message_counts, first_api_key, last_speaker
        )

        if cb:
            cb.emit_spontaneous_next(selected_name, method, turn, max_turns)

        results_list.append(
            {
                "turn": turn,
                "agent": current_agent["name"],
                "response": result.response,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "latency_ms": result.latency_ms,
                "next_agent": selected_name,
                "selection_method": method,
            }
        )

        current_agent = agent_map.get(selected_name, agents[0])

        if ctx.budget.is_exceeded():
            if cb:
                cb.emit_budget_reached(ctx.budget.used, ctx.budget.budget)
                cb.emit_session_paused("budget_reached")
            await _pause_session(session_id, "budget_reached")
            break

    return {
        "status": "ok",
        "mode": "spontaneous",
        "turns_completed": len(results_list),
        "results": results_list,
        "budget": {"used": ctx.budget.used, "budget": ctx.budget.budget, "percent": ctx.budget.percent},
    }


# -- Stop, Reset, Retry, Budget -----------------------------------------------


@router.post("/sandbox/{session_id}/stop")
async def stop_session(session_id: str) -> dict[str, str]:
    """Stop (cancel active LLM streams)."""
    ctx = registry.get(session_id)
    if ctx:
        ctx.stop()

    async with get_db() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        await repo.update(session_id, {"status": "paused", "updated_at": datetime.now(UTC).isoformat()})

    log.info("session_stopped", id=session_id)
    return {"status": "stopped"}


@router.post("/sandbox/{session_id}/reset")
async def reset_session(session_id: str) -> dict[str, str]:
    """Clear messages but keep agents and positions."""
    async with get_db() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        await db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        await repo.update(session_id, {"status": "active", "updated_at": datetime.now(UTC).isoformat()})
        await db.commit()

    log.info("session_reset", id=session_id)
    return {"status": "reset"}


@router.post("/sandbox/{session_id}/retry/{message_id}")
async def retry_message(session_id: str, message_id: int, body: RetryRequest | None = None) -> dict[str, Any]:
    """Retry a failed message. Optionally provide new content."""
    _demo_gate()
    settings = get_settings()

    async with get_db() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        # Get the failed message
        cursor = await db.execute("SELECT * FROM messages WHERE id = ? AND session_id = ?", (message_id, session_id))
        msg_row = await cursor.fetchone()
        if not msg_row:
            raise HTTPException(status_code=404, detail="Message not found")

        msg = dict(msg_row)
        if msg.get("status") != "error":
            raise HTTPException(status_code=400, detail="Can only retry failed messages")

        agents = await _get_session_agents(db, session_id)
        target_name = msg.get("to_agent", "")

        target_agent = None
        for a in agents:
            if a["name"] == target_name:
                target_agent = a
                break
        if not target_agent:
            raise HTTPException(status_code=400, detail=f"Agent '{target_name}' not found in session")

        api_key = await _get_agent_api_key(db, target_agent)

        # Budget
        msg_repo = MessageRepository(db)
        db_tokens = await msg_repo.get_token_sum(session_id)
        budget = BudgetCounter(session.get("token_budget", 100_000), db_tokens)

    content = body.content if body and body.content else msg.get("content", "")
    provider = get_provider(test_mode=settings.test_mode)

    system_prompt = _build_effective_system_prompt(target_agent, target_agent.get("capabilities", []))
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": content},
    ]

    request_id = f"req_{uuid.uuid4().hex[:8]}"
    runner = AgentRunner(provider=provider)  # type: ignore[arg-type]

    try:
        result = await runner.run(
            agent=target_agent,
            messages=messages,
            api_key=api_key,
            session_agents=agents,
            call_graph=CallGraph(),
            request_id=request_id,
        )
    except AgentRunError as exc:
        await _record_error_message(session_id, target_agent["name"], str(exc), request_id)
        return {"status": "error", "error": str(exc)}

    budget.record(result.tokens_in, result.tokens_out)
    await _record_agent_message(session_id, target_agent["name"], result, request_id)
    metrics.record_message(result.tokens_in, result.tokens_out, result.latency_ms)

    return {
        "status": "ok",
        "response": result.response,
        "agent": target_agent["name"],
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
        "latency_ms": result.latency_ms,
    }


@router.put("/sandbox/{session_id}/budget")
async def update_budget(session_id: str, body: BudgetUpdate) -> dict[str, Any]:
    async with get_db() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        await repo.update(
            session_id,
            {
                "token_budget": body.token_budget,
                "updated_at": datetime.now(UTC).isoformat(),
            },
        )

        # If session was paused due to budget and new budget allows continuation
        msg_repo = MessageRepository(db)
        tokens_used = await msg_repo.get_token_sum(session_id)
        if tokens_used < body.token_budget and session.get("status") == "paused":
            await repo.update(session_id, {"status": "active"})

    log.info("budget_updated", session=session_id, new_budget=body.token_budget)
    return {"status": "ok", "token_budget": body.token_budget, "tokens_used": tokens_used}


@router.get("/sandbox/{session_id}/messages")
async def get_messages(session_id: str) -> list[dict[str, Any]]:
    """Full message log for a session."""
    async with get_db() as db:
        repo = SessionRepository(db)
        session = await repo.get_by_id(session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        msg_repo = MessageRepository(db)
        messages = await msg_repo.get_by_session(session_id, limit=1000)

    return [_msg_to_dict(m) for m in messages]


# -- DB write helpers ---------------------------------------------------------


async def _record_agent_message(
    session_id: str,
    agent_name: str,
    result: Any,
    request_id: str,
) -> None:
    """Persist a successful agent response to the messages table."""
    async with get_db() as db:
        msg_repo = MessageRepository(db)
        await msg_repo.insert(
            {
                "session_id": session_id,
                "request_id": request_id,
                "from_type": "agent",
                "from_agent": agent_name,
                "to_agent": "user",
                "content": result.response,
                "tokens_in": result.tokens_in,
                "tokens_out": result.tokens_out,
                "latency_ms": result.latency_ms,
                "status": "success",
            }
        )


async def _record_error_message(
    session_id: str,
    agent_name: str,
    error: str,
    request_id: str,
) -> None:
    """Persist an error message to the messages table."""
    async with get_db() as db:
        msg_repo = MessageRepository(db)
        await msg_repo.insert(
            {
                "session_id": session_id,
                "request_id": request_id,
                "from_type": "agent",
                "from_agent": agent_name,
                "to_agent": "user",
                "content": None,
                "tokens_in": 0,
                "tokens_out": 0,
                "latency_ms": None,
                "status": "error",
                "error_detail": error,
            }
        )


async def _pause_session(session_id: str, reason: str) -> None:
    """Pause a session (e.g. budget reached)."""
    async with get_db() as db:
        repo = SessionRepository(db)
        await repo.update(session_id, {"status": "paused", "updated_at": datetime.now(UTC).isoformat()})
    log.info("session_paused", id=session_id, reason=reason)
