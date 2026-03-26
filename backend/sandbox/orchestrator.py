"""Sandbox orchestrator: turn management, auto-alternate, spontaneous mode, budget tracking."""

from __future__ import annotations

import random
import uuid
from collections import defaultdict
from typing import Any

import structlog

from backend.agents.runtime import AgentRunError, AgentRunner, AgentTurnResult, StateCallback
from backend.agents.tools import CallGraph
from backend.endpoints.providers import LLMProvider

log = structlog.get_logger()

# -- Hybrid budget counter ----------------------------------------------------


class BudgetCounter:
    """Hybrid in-memory budget counter with DB reconciliation.

    In-memory counter is incremented immediately after each LLM call.
    Pre-call checks reject calls if budget is within one max_tokens of the limit.
    SUM query reconciles on session load.
    """

    def __init__(self, budget: int, initial_used: int = 0):
        self.budget = budget
        self._used = initial_used

    @property
    def used(self) -> int:
        return self._used

    @property
    def remaining(self) -> int:
        return max(0, self.budget - self._used)

    @property
    def percent(self) -> float:
        if self.budget <= 0:
            return 100.0
        return round(self._used / self.budget * 100, 1)

    def can_call(self, max_tokens: int) -> bool:
        """Pre-call check: reject if budget is within one max_tokens of limit."""
        return self._used + max_tokens <= self.budget

    def record(self, tokens_in: int, tokens_out: int) -> None:
        """Record token usage from a completed call."""
        self._used += tokens_in + tokens_out

    def reconcile(self, db_total: int) -> None:
        """Reconcile with authoritative DB total on session load."""
        self._used = db_total

    def is_warning(self) -> bool:
        """True if at or above 80% budget."""
        return self.percent >= 80.0

    def is_exceeded(self) -> bool:
        """True if at or above 100% budget."""
        return self._used >= self.budget


# -- Turn context -------------------------------------------------------------


class TurnContext:
    """Holds state for a single sandbox prompt flow."""

    def __init__(
        self,
        session_id: str,
        mode: str,
        agents: list[dict[str, Any]],
        budget: BudgetCounter,
        provider: LLMProvider,
        callback: StateCallback | None = None,
    ):
        self.session_id = session_id
        self.mode = mode
        self.agents = agents
        self.budget = budget
        self.provider = provider
        self.callback = callback
        self.runner = AgentRunner(provider=provider, callback=callback)
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True
        self.runner.cancel()

    @property
    def is_stopped(self) -> bool:
        return self._stopped


# -- Auto-alternate turn logic ------------------------------------------------


def build_auto_alternate_messages(
    agent_name: str,
    all_messages: list[dict[str, Any]],
    system_prompt: str,
    agents_in_session: list[str],
) -> list[dict[str, Any]]:
    """Build messages for auto-alternate mode (Debate Club).

    Each agent sees:
    - System prompt as role:system
    - User's original prompt as role:user
    - Own previous responses as role:assistant
    - Other agent's responses as role:user with prefix "[OtherAgent]: ..."
    """
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]

    for msg in all_messages:
        from_agent = msg.get("from_agent", "")
        from_type = msg.get("from_type", "")
        content = msg.get("content", "")

        if from_type == "user":
            messages.append({"role": "user", "content": content})
        elif from_agent == agent_name:
            messages.append({"role": "assistant", "content": content})
        elif from_agent:
            # Other agent's response → presented as user message with prefix
            messages.append({"role": "user", "content": f"[{from_agent}]: {content}"})

    return messages


async def run_auto_alternate_turn(
    ctx: TurnContext,
    agent_a: dict[str, Any],
    agent_b: dict[str, Any],
    all_messages: list[dict[str, Any]],
    api_key_a: str,
    api_key_b: str,
    current_agent: str,
    round_num: int,
    max_rounds: int,
) -> list[AgentTurnResult]:
    """Run one turn of auto-alternate: current agent responds.

    Returns list of results (one per agent that responded).
    """
    results: list[AgentTurnResult] = []

    agent = agent_a if current_agent == agent_a["name"] else agent_b
    api_key = api_key_a if current_agent == agent_a["name"] else api_key_b
    system_prompt = agent.get("system_prompt", "")

    messages = build_auto_alternate_messages(
        agent["name"],
        all_messages,
        system_prompt,
        [agent_a["name"], agent_b["name"]],
    )

    if not ctx.budget.can_call(agent.get("max_tokens", 4096)):
        log.warning("budget_exceeded_pre_call", session=ctx.session_id, agent=agent["name"])
        return results

    if ctx.is_stopped:
        return results

    request_id = f"req_{uuid.uuid4().hex[:8]}"

    try:
        result = await ctx.runner.run(
            agent=agent,
            messages=messages,
            api_key=api_key,
            session_agents=ctx.agents,
            call_graph=CallGraph(),
            request_id=request_id,
        )
        ctx.budget.record(result.tokens_in, result.tokens_out)
        results.append(result)
    except AgentRunError as exc:
        log.warning("auto_alternate_agent_error", agent=agent["name"], error=str(exc))

    return results


# -- Spontaneous mode ---------------------------------------------------------


async def select_next_speaker_llm(
    provider: LLMProvider,
    agent_names: list[str],
    recent_messages: list[dict[str, Any]],
    api_key: str,
    last_speaker: str | None = None,
) -> str | None:
    """Use a lightweight LLM call to select the next speaker.

    Returns agent name or None if selection fails.
    """
    if not agent_names:
        return None

    # Build a compact context
    recent_lines = []
    for msg in recent_messages[-5:]:
        speaker = msg.get("from_agent") or msg.get("from_type", "user")
        content = (msg.get("content", "") or "")[:200]
        recent_lines.append(f"{speaker}: {content}")

    context = "\n".join(recent_lines) if recent_lines else "(conversation just started)"

    prompt = (
        f"Given this conversation:\n{context}\n\n"
        f"Which agent should speak next? Choose from: {', '.join(agent_names)}.\n"
        f"Respond with only the agent name, nothing else."
    )

    try:
        messages = [{"role": "user", "content": prompt}]
        stream = await provider.complete(
            messages=messages,
            model="gpt-4o-mini",
            stream=False,
            max_tokens=20,
            temperature=0.3,
            api_key=api_key,
        )
        chunks: list[str] = []
        async for chunk in stream:
            chunks.append(chunk)
        response = "".join(chunks).strip()

        # Match response to an agent name
        for name in agent_names:
            if name.lower() in response.lower():
                return name

        log.warning("spontaneous_llm_no_match", response=response, agents=agent_names)
        return None
    except Exception as exc:
        log.warning("spontaneous_llm_failed", error=str(exc))
        return None


def select_next_speaker_weighted(
    agent_names: list[str],
    message_counts: dict[str, int],
    last_speaker: str | None = None,
) -> str:
    """Weighted random fallback: agents who haven't spoken recently have higher probability."""
    if not agent_names:
        raise ValueError("No agents to select from")

    # Calculate weights: inverse of message count + 1 (so agents with 0 messages have weight 1)
    max_count = max(message_counts.values()) if message_counts else 0
    weights: list[float] = []
    candidates = list(agent_names)

    for name in candidates:
        count = message_counts.get(name, 0)
        # Higher weight for agents who spoke less
        weight = (max_count - count + 1) * 2.0
        # Reduce weight for last speaker to avoid immediate repeat
        if name == last_speaker:
            weight *= 0.3
        weights.append(max(weight, 0.1))

    selected = random.choices(candidates, weights=weights, k=1)[0]
    return selected


async def select_next_speaker(
    provider: LLMProvider,
    agent_names: list[str],
    recent_messages: list[dict[str, Any]],
    message_counts: dict[str, int],
    api_key: str,
    last_speaker: str | None = None,
) -> tuple[str, str]:
    """Select next speaker: try LLM selector first, fall back to weighted random.

    Returns (agent_name, method) where method is "llm_selector" or "weighted_random".
    """
    # Try LLM selector first
    selected = await select_next_speaker_llm(provider, agent_names, recent_messages, api_key, last_speaker)
    if selected:
        return selected, "llm_selector"

    # Fallback to weighted random
    selected = select_next_speaker_weighted(agent_names, message_counts, last_speaker)
    return selected, "weighted_random"


# -- Metrics tracking ---------------------------------------------------------


class SessionMetrics:
    """In-memory metrics for GET /metrics."""

    def __init__(self) -> None:
        self.total_sessions: int = 0
        self.total_messages: int = 0
        self.total_tokens: int = 0
        self._latencies: list[float] = []
        self.total_errors: int = 0
        self.errors_by_type: dict[str, int] = defaultdict(int)
        self.active_ws_connections: int = 0

    def record_session(self) -> None:
        self.total_sessions += 1

    def record_message(self, tokens_in: int, tokens_out: int, latency_ms: float) -> None:
        self.total_messages += 1
        self.total_tokens += tokens_in + tokens_out
        self._latencies.append(latency_ms)

    def record_error(self, error_type: str) -> None:
        self.total_errors += 1
        self.errors_by_type[error_type] += 1

    def ws_connect(self) -> None:
        self.active_ws_connections += 1

    def ws_disconnect(self) -> None:
        self.active_ws_connections = max(0, self.active_ws_connections - 1)

    @property
    def avg_latency_ms(self) -> float:
        if not self._latencies:
            return 0.0
        return round(sum(self._latencies) / len(self._latencies), 1)

    @property
    def error_rate(self) -> float:
        if self.total_messages == 0:
            return 0.0
        return round(self.total_errors / self.total_messages * 100, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_sessions": self.total_sessions,
            "total_messages": self.total_messages,
            "total_tokens": self.total_tokens,
            "avg_latency_ms": self.avg_latency_ms,
            "error_rate": self.error_rate,
            "errors_by_type": dict(self.errors_by_type),
            "active_ws_connections": self.active_ws_connections,
        }


# Singleton metrics instance
metrics = SessionMetrics()


# -- Active session registry (for graceful shutdown) --------------------------


class SessionRegistry:
    """Tracks active orchestration contexts for cancellation on shutdown."""

    def __init__(self) -> None:
        self._sessions: dict[str, TurnContext] = {}

    def register(self, session_id: str, ctx: TurnContext) -> None:
        self._sessions[session_id] = ctx

    def unregister(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def get(self, session_id: str) -> TurnContext | None:
        return self._sessions.get(session_id)

    def cancel_all(self) -> int:
        """Cancel all active sessions. Returns count of cancelled sessions."""
        count = 0
        for ctx in self._sessions.values():
            ctx.stop()
            count += 1
        self._sessions.clear()
        return count


# Singleton registry
registry = SessionRegistry()
