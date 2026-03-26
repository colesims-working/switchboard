"""Agent runtime: execution engine with state machine, streaming, context windowing, and retries."""

from __future__ import annotations

import asyncio
import json
import time
from enum import StrEnum
from functools import lru_cache
from typing import Any

import structlog

from backend.agents.tools import (
    CallGraph,
    CycleDetectedError,
    DepthExceededError,
    ToolExecutionError,
    execute_tool,
    get_tool_schemas,
)
from backend.endpoints.providers import LLMProvider
from backend.utils.redact import redact_payload

log = structlog.get_logger()

# Transient HTTP error codes that warrant retry
_TRANSIENT_CODES = {429, 500, 502, 503}
_MAX_RETRIES = 3
_BACKOFF_SECONDS = [1, 2, 4]

# Default context limits by model family (tokens)
_MODEL_CONTEXT_LIMITS: dict[str, int] = {
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
}
_DEFAULT_CONTEXT_LIMIT = 8_192


class AgentState(StrEnum):
    """Agent state machine states."""

    IDLE = "idle"
    THINKING = "thinking"
    STREAMING = "streaming"
    TOOL_EXECUTING = "tool_executing"
    ERROR = "error"


class AgentRunError(Exception):
    """Raised when an agent run fails permanently."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


# -- Context windowing --------------------------------------------------------


@lru_cache(maxsize=128)
def _count_system_prompt_tokens(prompt: str, model: str, provider_class: str) -> int:
    """LRU-cached token count for system prompts. Cache key includes provider class name."""
    # Import here to avoid circular deps — the caller passes a provider
    # We use a simple fallback; the real counting happens via the provider instance
    return len(prompt) // 4  # Placeholder; overridden by caller


def count_tokens_cached(text: str, model: str, provider: LLMProvider, *, is_system_prompt: bool = False) -> int:
    """Count tokens, using LRU cache for system prompts."""
    if is_system_prompt:
        # Use the cached version keyed by (text, model, provider_class_name)
        cached = _count_system_prompt_tokens(text, model, type(provider).__name__)
        if cached != len(text) // 4:
            return cached
        # First call or cache miss: compute and update
        count = provider.count_tokens(text, model)
        # Update the cache by calling with same args (lru_cache handles it)
        # Actually, we need to store the real value. Use a side-channel dict.
        _system_prompt_cache[(text, model)] = count
        return count
    return provider.count_tokens(text, model)


# Side-channel for exact system prompt token counts
_system_prompt_cache: dict[tuple[str, str], int] = {}


def get_system_prompt_tokens(text: str, model: str, provider: LLMProvider) -> int:
    """Get cached token count for a system prompt."""
    key = (text, model)
    if key not in _system_prompt_cache:
        _system_prompt_cache[key] = provider.count_tokens(text, model)
    return _system_prompt_cache[key]


def get_context_limit(model: str) -> int:
    """Return the context window size for a model."""
    for prefix, limit in _MODEL_CONTEXT_LIMITS.items():
        if model.startswith(prefix):
            return limit
    return _DEFAULT_CONTEXT_LIMIT


def apply_sliding_window(
    messages: list[dict[str, Any]],
    model: str,
    provider: LLMProvider,
    max_tokens_reply: int,
) -> list[dict[str, Any]]:
    """Apply sliding window context management.

    Keeps the system prompt and trims the oldest non-system messages
    when the conversation approaches the model's context limit.

    Returns a new list — does not mutate the input.
    """
    if not messages:
        return messages

    context_limit = get_context_limit(model)
    # Reserve space for the reply
    available = context_limit - max_tokens_reply

    # Separate system message from the rest
    system_msgs = [m for m in messages if m.get("role") == "system"]
    other_msgs = [m for m in messages if m.get("role") != "system"]

    # Count system prompt tokens (cached)
    system_tokens = 0
    for msg in system_msgs:
        system_tokens += get_system_prompt_tokens(msg.get("content", ""), model, provider)

    available -= system_tokens
    if available <= 0:
        # System prompt alone exceeds the limit — just return it
        return system_msgs

    # Add messages from newest to oldest until we fill the window
    kept: list[dict[str, Any]] = []
    total = 0
    for msg in reversed(other_msgs):
        msg_tokens = provider.count_tokens(msg.get("content", ""), model)
        if total + msg_tokens > available:
            break
        kept.append(msg)
        total += msg_tokens

    # Restore chronological order
    kept.reverse()

    return system_msgs + kept


# -- Retry logic --------------------------------------------------------------


def _is_transient_error(exc: Exception) -> bool:
    """Check if an exception represents a transient error worth retrying."""
    exc_str = str(exc).lower()

    # Check for HTTP status codes in the exception message
    for code in _TRANSIENT_CODES:
        if str(code) in exc_str:
            return True

    # Check for timeout
    if "timeout" in exc_str or "timed out" in exc_str:
        return True

    # Check for connection errors
    return "connection" in exc_str and ("reset" in exc_str or "refused" in exc_str)


def _is_permanent_error(exc: Exception) -> bool:
    """Check if an exception represents a permanent error (no retry)."""
    exc_str = str(exc)
    return any(str(code) in exc_str for code in (401, 403))


# -- State machine callbacks (placeholder for WebSocket event emission) -------


class StateCallback:
    """Callback interface for state transitions. Subclass for WebSocket emission."""

    async def on_state_change(self, agent_name: str, from_state: AgentState, to_state: AgentState) -> None:
        log.debug("state_change", agent=agent_name, from_state=from_state.value, to_state=to_state.value)

    async def on_stream_delta(self, agent_name: str, delta: str, request_id: str) -> None:
        pass

    async def on_tool_called(self, agent_name: str, tool: str, args: dict[str, Any], request_id: str) -> None:
        log.debug("tool_called", agent=agent_name, tool=tool)

    async def on_tool_result(self, agent_name: str, tool: str, result: str, request_id: str) -> None:
        log.debug("tool_result", agent=agent_name, tool=tool, result_len=len(result))

    async def on_error(self, agent_name: str, error: str, request_id: str, retry: int | None = None) -> None:
        log.warning("agent_error", agent=agent_name, error=error, retry=retry)


# -- Agent runner -------------------------------------------------------------


class AgentRunner:
    """Executes a single agent turn with state machine, streaming, tools, and retries."""

    def __init__(
        self,
        provider: LLMProvider,
        callback: StateCallback | None = None,
    ):
        self.provider = provider
        self.callback = callback or StateCallback()
        self._cancel_event: asyncio.Event = asyncio.Event()

    async def run(
        self,
        *,
        agent: dict[str, Any],
        messages: list[dict[str, Any]],
        api_key: str,
        session_agents: list[dict[str, Any]] | None = None,
        call_graph: CallGraph | None = None,
        request_id: str = "",
    ) -> AgentTurnResult:
        """Execute a full agent turn (may include multiple thinking ↔ tool_executing loops).

        Args:
            agent: Agent config dict from DB.
            messages: Conversation history (system + user/assistant messages).
            api_key: Decrypted API key.
            session_agents: Other agents in the sandbox (for tool dispatch).
            call_graph: Call chain tracker (for nested call_agent).
            request_id: Request correlation ID.

        Returns:
            AgentTurnResult with response text, token counts, and latency.
        """
        agent_name = agent.get("name", "unknown")
        model = agent.get("model", "gpt-4o")
        max_tokens = agent.get("max_tokens", 4096)
        temperature = agent.get("temperature", 0.7)

        tools_raw = agent.get("tools", "[]") or "[]"
        agent_tools: list[str] = json.loads(tools_raw) if isinstance(tools_raw, str) else tools_raw
        tool_schemas = get_tool_schemas(agent_tools)

        if call_graph is None:
            call_graph = CallGraph()

        if session_agents is None:
            session_agents = []

        # Apply sliding window before sending
        windowed = apply_sliding_window(messages, model, self.provider, max_tokens)

        # Redact sensitive data from messages before logging
        redacted = redact_payload(windowed)
        log.info(
            "agent_run_start", agent=agent_name, messages_count=len(windowed), redacted_preview=str(redacted)[:200]
        )

        state = AgentState.IDLE
        total_tokens_in = 0
        total_tokens_out = 0
        start_time = time.time()
        response_text = ""

        # Loop for thinking ↔ tool_executing cycles
        current_messages = list(windowed)
        max_tool_loops = 10  # Safety limit

        for _loop_idx in range(max_tool_loops):
            if self._is_cancelled():
                raise AgentRunError("Stream cancelled by user", retryable=False)

            # Transition to thinking
            await self.callback.on_state_change(agent_name, state, AgentState.THINKING)
            state = AgentState.THINKING

            # Make LLM call with retries
            llm_result = await self._call_with_retries(
                messages=current_messages,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                api_key=api_key,
                tool_schemas=tool_schemas,
                agent_name=agent_name,
                request_id=request_id,
            )

            total_tokens_in += llm_result.tokens_in
            total_tokens_out += llm_result.tokens_out

            # Check for tool calls
            if llm_result.tool_calls:
                await self.callback.on_state_change(agent_name, state, AgentState.TOOL_EXECUTING)
                state = AgentState.TOOL_EXECUTING

                # Add the assistant message with tool calls to history
                current_messages.append(
                    {
                        "role": "assistant",
                        "content": llm_result.text or None,
                        "tool_calls": llm_result.tool_calls,
                    }
                )

                # Execute each tool call
                for tc in llm_result.tool_calls:
                    tool_name = tc.get("function", {}).get("name", "")
                    tool_args_raw = tc.get("function", {}).get("arguments", "{}")
                    tool_call_id = tc.get("id", "")

                    try:
                        tool_args = json.loads(tool_args_raw) if isinstance(tool_args_raw, str) else tool_args_raw
                    except json.JSONDecodeError:
                        tool_args = {}

                    await self.callback.on_tool_called(agent_name, tool_name, tool_args, request_id)

                    # Dispatch built-in tools
                    if tool_name in ("discover_agents", "call_agent"):
                        try:
                            tool_result = await execute_tool(
                                tool_name=tool_name,
                                arguments=tool_args,
                                session_agents=session_agents,
                                call_graph=call_graph,
                                run_agent_fn=self._make_run_agent_fn(api_key, session_agents, call_graph),
                            )
                        except (CycleDetectedError, DepthExceededError, ToolExecutionError) as exc:
                            tool_result = json.dumps({"error": str(exc)})
                    else:
                        # Pass-through tool: surface in UI, no server-side execution
                        tool_result = json.dumps(
                            {
                                "status": "pass_through",
                                "message": f"Tool '{tool_name}' requires external execution.",
                            }
                        )

                    await self.callback.on_tool_result(agent_name, tool_name, tool_result, request_id)

                    # Inject tool result into conversation
                    current_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_call_id,
                            "content": tool_result,
                        }
                    )

                # Continue loop — agent re-enters thinking with tool results
                continue

            # No tool calls — we have a final response
            response_text = llm_result.text

            # Transition to streaming → idle
            await self.callback.on_state_change(agent_name, state, AgentState.STREAMING)
            state = AgentState.STREAMING
            await self.callback.on_state_change(agent_name, state, AgentState.IDLE)
            state = AgentState.IDLE
            break
        else:
            # Exhausted tool loops
            log.warning("agent_tool_loop_limit", agent=agent_name, loops=max_tool_loops)
            response_text = llm_result.text if llm_result else ""

        latency_ms = round((time.time() - start_time) * 1000, 1)

        return AgentTurnResult(
            response=response_text,
            tokens_in=total_tokens_in,
            tokens_out=total_tokens_out,
            latency_ms=latency_ms,
            messages=current_messages,
        )

    async def _call_with_retries(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
        temperature: float,
        api_key: str,
        tool_schemas: list[dict[str, Any]],
        agent_name: str,
        request_id: str,
    ) -> LLMCallResult:
        """Make an LLM call with exponential backoff retries for transient errors."""
        last_exc: Exception | None = None

        for attempt in range(_MAX_RETRIES + 1):
            if self._is_cancelled():
                raise AgentRunError("Stream cancelled by user", retryable=False)

            try:
                kwargs: dict[str, Any] = {
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "api_key": api_key,
                }
                if tool_schemas:
                    kwargs["tools"] = tool_schemas

                stream = await self.provider.complete(
                    messages=messages,
                    model=model,
                    stream=True,
                    **kwargs,
                )

                # Collect streamed response
                chunks: list[str] = []
                async for delta in stream:
                    if self._is_cancelled():
                        raise AgentRunError("Stream cancelled by user", retryable=False)
                    chunks.append(delta)
                    await self.callback.on_stream_delta(agent_name, delta, request_id)

                text = "".join(chunks).strip()

                # Token counting
                msg_text = " ".join(m.get("content", "") or "" for m in messages)
                tokens_in = self.provider.count_tokens(msg_text, model)
                tokens_out = self.provider.count_tokens(text, model)

                return LLMCallResult(
                    text=text,
                    tokens_in=tokens_in,
                    tokens_out=tokens_out,
                    tool_calls=None,
                )

            except AgentRunError:
                raise
            except Exception as exc:
                last_exc = exc

                if _is_permanent_error(exc):
                    await self.callback.on_error(agent_name, str(exc), request_id)
                    raise AgentRunError(f"Permanent error: {exc}", retryable=False) from exc

                if _is_transient_error(exc) and attempt < _MAX_RETRIES:
                    backoff = _BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)]
                    await self.callback.on_error(
                        agent_name,
                        f"{exc}, retrying ({attempt + 1}/{_MAX_RETRIES})",
                        request_id,
                        retry=attempt + 1,
                    )
                    log.warning(
                        "agent_retry",
                        agent=agent_name,
                        attempt=attempt + 1,
                        backoff_s=backoff,
                        error=str(exc),
                    )
                    await asyncio.sleep(backoff)
                    continue

                # Non-transient or exhausted retries
                await self.callback.on_error(agent_name, str(exc), request_id)
                raise AgentRunError(f"LLM call failed after {attempt + 1} attempts: {exc}", retryable=False) from exc

        # Should not reach here, but just in case
        raise AgentRunError(f"LLM call failed: {last_exc}", retryable=False)

    def _make_run_agent_fn(
        self,
        api_key: str,
        session_agents: list[dict[str, Any]],
        call_graph: CallGraph,
    ) -> Any:
        """Create a callable for call_agent tool dispatch."""

        async def _run_agent(agent_name: str, message: str, cg: CallGraph) -> str:
            # Find the target agent
            target = None
            for a in session_agents:
                if a.get("name", "").lower() == agent_name.lower():
                    target = a
                    break

            if not target:
                return json.dumps({"error": f"Agent '{agent_name}' not found"})

            # Build minimal messages for the sub-agent
            system_prompt = target.get("system_prompt", "")
            sub_messages: list[dict[str, Any]] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message},
            ]

            result = await self.run(
                agent=target,
                messages=sub_messages,
                api_key=api_key,
                session_agents=session_agents,
                call_graph=cg,
                request_id="",
            )
            return result.response

        return _run_agent

    def cancel(self) -> None:
        """Cancel the current run."""
        if self._cancel_event:
            self._cancel_event.set()

    def _is_cancelled(self) -> bool:
        return self._cancel_event.is_set()


# -- Result types -------------------------------------------------------------


class LLMCallResult:
    """Result of a single LLM API call."""

    __slots__ = ("text", "tokens_in", "tokens_out", "tool_calls")

    def __init__(
        self,
        text: str,
        tokens_in: int,
        tokens_out: int,
        tool_calls: list[dict[str, Any]] | None,
    ):
        self.text = text
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.tool_calls = tool_calls


class AgentTurnResult:
    """Result of a complete agent turn (may include multiple LLM calls via tool loops)."""

    __slots__ = ("response", "tokens_in", "tokens_out", "latency_ms", "messages")

    def __init__(
        self,
        response: str,
        tokens_in: int,
        tokens_out: int,
        latency_ms: float,
        messages: list[dict[str, Any]],
    ):
        self.response = response
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out
        self.latency_ms = latency_ms
        self.messages = messages
