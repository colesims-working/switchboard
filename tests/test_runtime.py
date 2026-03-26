"""Tests for agent runtime: tool dispatch, cycle detection, depth limit, context windowing, retry logic, redaction."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock

import pytest

from backend.agents.runtime import (
    AgentRunError,
    AgentRunner,
    AgentState,
    AgentTurnResult,
    StateCallback,
    apply_sliding_window,
    get_context_limit,
    get_system_prompt_tokens,
)
from backend.agents.tools import (
    CallGraph,
    CycleDetectedError,
    DepthExceededError,
    execute_tool,
)
from backend.endpoints.providers import MockLLMProvider
from backend.utils.redact import redact_payload

# -- Helpers ------------------------------------------------------------------


class TrackingCallback(StateCallback):
    """Records state transitions for test assertions."""

    def __init__(self) -> None:
        self.transitions: list[tuple[str, AgentState, AgentState]] = []
        self.deltas: list[str] = []
        self.tools_called: list[tuple[str, str]] = []
        self.errors: list[str] = []

    async def on_state_change(self, agent_name: str, from_state: AgentState, to_state: AgentState) -> None:
        self.transitions.append((agent_name, from_state, to_state))

    async def on_stream_delta(self, agent_name: str, delta: str, request_id: str) -> None:
        self.deltas.append(delta)

    async def on_tool_called(self, agent_name: str, tool: str, args: dict[str, Any], request_id: str) -> None:
        self.tools_called.append((agent_name, tool))

    async def on_error(self, agent_name: str, error: str, request_id: str, retry: int | None = None) -> None:
        self.errors.append(error)


def _make_agent(name: str = "TestAgent", tools: list[str] | None = None, **overrides: Any) -> dict[str, Any]:
    """Create a minimal agent config dict."""
    return {
        "id": f"agent-{name.lower()}",
        "name": name,
        "model": "gpt-4o",
        "system_prompt": f"You are {name}.",
        "tools": json.dumps(tools or []),
        "temperature": 0.7,
        "max_tokens": 4096,
        "capabilities": [],
        **overrides,
    }


class FailingProvider(MockLLMProvider):
    """Provider that fails N times before succeeding."""

    def __init__(self, fail_count: int = 1, error_code: int = 429):
        self._fail_count = fail_count
        self._calls = 0
        self._error_code = error_code

    async def complete(
        self, messages: list[dict[str, Any]], model: str, stream: bool = True, **kwargs: Any
    ) -> AsyncIterator[str]:
        self._calls += 1
        if self._calls <= self._fail_count:
            raise Exception(f"HTTP {self._error_code}: Rate limited")  # noqa: TRY002

        return await super().complete(messages, model, stream, **kwargs)


class PermanentFailProvider(MockLLMProvider):
    """Provider that always returns a 401 error."""

    async def complete(
        self, messages: list[dict[str, Any]], model: str, stream: bool = True, **kwargs: Any
    ) -> AsyncIterator[str]:
        raise Exception("HTTP 401: Invalid API key")  # noqa: TRY002


# -- Tool dispatch tests ------------------------------------------------------


class TestToolDispatch:
    async def test_discover_agents_by_capability(self) -> None:
        agents = [
            {"name": "Researcher", "capabilities": ["research", "analysis"], "model": "gpt-4o"},
            {"name": "Editor", "capabilities": ["editing"], "model": "gpt-4o"},
        ]
        result = await execute_tool(
            "discover_agents",
            {"capability": "research"},
            agents,
            CallGraph(),
        )
        parsed = json.loads(result)
        assert len(parsed) == 1
        assert parsed[0]["name"] == "Researcher"

    async def test_discover_agents_by_name(self) -> None:
        agents = [
            {"name": "Alpha", "capabilities": [], "model": "gpt-4o"},
            {"name": "Beta", "capabilities": [], "model": "gpt-4o"},
        ]
        result = await execute_tool(
            "discover_agents",
            {"name": "Beta"},
            agents,
            CallGraph(),
        )
        parsed = json.loads(result)
        assert len(parsed) == 1
        assert parsed[0]["name"] == "Beta"

    async def test_discover_agents_no_match(self) -> None:
        agents = [{"name": "X", "capabilities": ["coding"], "model": "gpt-4o"}]
        result = await execute_tool(
            "discover_agents",
            {"capability": "nonexistent"},
            agents,
            CallGraph(),
        )
        assert json.loads(result) == []

    async def test_call_agent_no_run_fn(self) -> None:
        """call_agent without a run function should return an error."""
        agents = [{"name": "Target", "capabilities": [], "model": "gpt-4o"}]
        result = await execute_tool(
            "call_agent",
            {"agent_name": "Target", "message": "Hello"},
            agents,
            CallGraph(),
            run_agent_fn=None,
        )
        parsed = json.loads(result)
        assert "error" in parsed

    async def test_call_agent_target_not_found(self) -> None:
        result = await execute_tool(
            "call_agent",
            {"agent_name": "Ghost", "message": "Hello"},
            [],
            CallGraph(),
            run_agent_fn=AsyncMock(return_value="response"),
        )
        parsed = json.loads(result)
        assert "not found" in parsed["error"]

    async def test_call_agent_success(self) -> None:
        agents = [{"name": "Helper", "capabilities": [], "model": "gpt-4o"}]
        mock_fn = AsyncMock(return_value="I can help with that!")
        result = await execute_tool(
            "call_agent",
            {"agent_name": "Helper", "message": "Help me"},
            agents,
            CallGraph(),
            run_agent_fn=mock_fn,
        )
        assert result == "I can help with that!"
        mock_fn.assert_awaited_once()


# -- Cycle detection tests ----------------------------------------------------


class TestCycleDetection:
    def test_no_cycle(self) -> None:
        cg = CallGraph()
        cg.push("A")
        cg.push("B")
        cg.push("C")
        assert cg.depth == 3

    def test_cycle_detected_direct(self) -> None:
        """A → B → A should be rejected."""
        cg = CallGraph()
        cg.push("A")
        cg.push("B")
        with pytest.raises(CycleDetectedError, match="Cycle detected"):
            cg.push("A")

    def test_cycle_detected_indirect(self) -> None:
        """A → B → C → A should be rejected."""
        cg = CallGraph()
        cg.push("A")
        cg.push("B")
        cg.push("C")
        with pytest.raises(CycleDetectedError, match="Cycle detected"):
            cg.push("A")

    def test_cycle_message_shows_path(self) -> None:
        cg = CallGraph()
        cg.push("Agent1")
        cg.push("Agent2")
        with pytest.raises(CycleDetectedError, match=r"Agent1 → Agent2 → Agent1"):
            cg.push("Agent1")

    async def test_call_agent_cycle_returns_error(self) -> None:
        """call_agent through execute_tool should return error JSON, not raise."""
        agents = [{"name": "A", "capabilities": [], "model": "gpt-4o"}]
        cg = CallGraph()
        cg.push("A")  # A is already in the chain

        result = await execute_tool(
            "call_agent",
            {"agent_name": "A", "message": "loop"},
            agents,
            cg,
            run_agent_fn=AsyncMock(),
        )
        parsed = json.loads(result)
        assert "Cycle detected" in parsed["error"]

    def test_pop_allows_reentry(self) -> None:
        """After popping, the same agent can be pushed again."""
        cg = CallGraph()
        cg.push("A")
        cg.push("B")
        cg.pop()  # Remove B
        # B can now be pushed again in a different branch
        cg.push("C")
        assert cg.chain == ["A", "C"]


# -- Depth limit tests --------------------------------------------------------


class TestDepthLimit:
    def test_depth_5_allowed(self) -> None:
        cg = CallGraph()
        for i in range(5):
            cg.push(f"Agent{i}")
        assert cg.depth == 5

    def test_depth_6_rejected(self) -> None:
        """6th hop should be rejected."""
        cg = CallGraph()
        for i in range(5):
            cg.push(f"Agent{i}")
        with pytest.raises(DepthExceededError, match="Maximum call depth exceeded"):
            cg.push("Agent5")

    async def test_depth_limit_via_execute_tool(self) -> None:
        """call_agent at depth 5 should return error JSON."""
        agents = [{"name": "Deep", "capabilities": [], "model": "gpt-4o"}]
        cg = CallGraph()
        for i in range(5):
            cg.push(f"Agent{i}")

        result = await execute_tool(
            "call_agent",
            {"agent_name": "Deep", "message": "go deeper"},
            agents,
            cg,
            run_agent_fn=AsyncMock(),
        )
        parsed = json.loads(result)
        assert "Maximum call depth exceeded" in parsed["error"]

    def test_copy_preserves_depth(self) -> None:
        cg = CallGraph()
        cg.push("A")
        cg.push("B")
        copy = cg.copy()
        assert copy.depth == 2
        assert copy.chain == ["A", "B"]
        # Mutating copy doesn't affect original
        copy.push("C")
        assert cg.depth == 2


# -- Context windowing tests --------------------------------------------------


class TestContextWindowing:
    def test_system_prompt_always_retained(self) -> None:
        provider = MockLLMProvider()
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "msg1"},
            {"role": "assistant", "content": "reply1"},
            {"role": "user", "content": "msg2"},
        ]
        result = apply_sliding_window(messages, "gpt-4o", provider, max_tokens_reply=4096)
        assert result[0]["role"] == "system"
        assert result[0]["content"] == "You are a helpful assistant."

    def test_old_messages_dropped_when_over_limit(self) -> None:
        """With a tiny context limit, oldest messages should be dropped."""
        provider = MockLLMProvider()
        # Create many messages that would exceed a small model's context
        messages = [{"role": "system", "content": "System prompt."}]
        for i in range(100):
            messages.append({"role": "user", "content": f"Message {i} " + "x" * 200})
            messages.append({"role": "assistant", "content": f"Reply {i} " + "y" * 200})

        result = apply_sliding_window(messages, "gpt-4", provider, max_tokens_reply=4096)

        # System prompt retained
        assert result[0]["role"] == "system"
        # Should have fewer messages than the original
        assert len(result) < len(messages)
        # Most recent messages should be present
        assert result[-1]["content"].startswith("Reply 99")

    def test_empty_messages(self) -> None:
        provider = MockLLMProvider()
        assert apply_sliding_window([], "gpt-4o", provider, max_tokens_reply=4096) == []

    def test_small_conversation_not_trimmed(self) -> None:
        provider = MockLLMProvider()
        messages = [
            {"role": "system", "content": "Brief."},
            {"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hello"},
        ]
        result = apply_sliding_window(messages, "gpt-4o", provider, max_tokens_reply=4096)
        assert len(result) == 3

    def test_get_context_limit_known_model(self) -> None:
        assert get_context_limit("gpt-4o") == 128_000
        assert get_context_limit("gpt-4o-mini") == 128_000
        assert get_context_limit("gpt-4") == 8_192

    def test_get_context_limit_unknown_model(self) -> None:
        assert get_context_limit("unknown-model-xyz") == 8_192

    def test_system_prompt_token_cache(self) -> None:
        provider = MockLLMProvider()
        prompt = "You are a test agent with a long system prompt."
        t1 = get_system_prompt_tokens(prompt, "gpt-4o", provider)
        t2 = get_system_prompt_tokens(prompt, "gpt-4o", provider)
        assert t1 == t2
        assert t1 > 0


# -- Retry logic tests --------------------------------------------------------


class TestRetryLogic:
    async def test_transient_error_retried_and_succeeds(self) -> None:
        """Provider fails once with 429, then succeeds."""
        provider = FailingProvider(fail_count=1, error_code=429)
        callback = TrackingCallback()
        runner = AgentRunner(provider=provider, callback=callback)  # type: ignore[arg-type]
        agent = _make_agent()

        messages = [
            {"role": "system", "content": "You are TestAgent."},
            {"role": "user", "content": "Hello"},
        ]

        result = await runner.run(
            agent=agent,
            messages=messages,
            api_key="sk-test",
            request_id="req-1",
        )

        assert result.response != ""
        # Should have logged a retry error
        assert len(callback.errors) >= 1
        assert "retrying" in callback.errors[0].lower() or "429" in callback.errors[0]

    async def test_permanent_error_fails_immediately(self) -> None:
        """401 should not retry."""
        provider = PermanentFailProvider()
        callback = TrackingCallback()
        runner = AgentRunner(provider=provider, callback=callback)  # type: ignore[arg-type]
        agent = _make_agent()

        messages = [
            {"role": "system", "content": "You are TestAgent."},
            {"role": "user", "content": "Hello"},
        ]

        with pytest.raises(AgentRunError, match="Permanent error"):
            await runner.run(agent=agent, messages=messages, api_key="sk-test")

    async def test_transient_error_exhausts_retries(self) -> None:
        """Provider fails 4 times (> max retries) with 500."""
        provider = FailingProvider(fail_count=4, error_code=500)
        callback = TrackingCallback()
        runner = AgentRunner(provider=provider, callback=callback)  # type: ignore[arg-type]
        agent = _make_agent()

        messages = [
            {"role": "system", "content": "You are TestAgent."},
            {"role": "user", "content": "Hello"},
        ]

        with pytest.raises(AgentRunError, match="failed after"):
            await runner.run(agent=agent, messages=messages, api_key="sk-test")

        # Should have retried 3 times
        assert len(callback.errors) >= 3


# -- Agent runner state machine tests ----------------------------------------


class TestAgentRunner:
    async def test_basic_run(self) -> None:
        provider = MockLLMProvider()
        callback = TrackingCallback()
        runner = AgentRunner(provider=provider, callback=callback)  # type: ignore[arg-type]
        agent = _make_agent()

        messages = [
            {"role": "system", "content": "You are TestAgent."},
            {"role": "user", "content": "Hello"},
        ]

        result = await runner.run(agent=agent, messages=messages, api_key="sk-test")

        assert isinstance(result, AgentTurnResult)
        assert result.response != ""
        assert result.tokens_in > 0
        assert result.tokens_out > 0
        assert result.latency_ms >= 0

    async def test_state_transitions(self) -> None:
        """Should go idle → thinking → streaming → idle."""
        provider = MockLLMProvider()
        callback = TrackingCallback()
        runner = AgentRunner(provider=provider, callback=callback)  # type: ignore[arg-type]
        agent = _make_agent()

        messages = [
            {"role": "system", "content": "You are TestAgent."},
            {"role": "user", "content": "Hello"},
        ]

        await runner.run(agent=agent, messages=messages, api_key="sk-test")

        states = [(t[1], t[2]) for t in callback.transitions]
        assert (AgentState.IDLE, AgentState.THINKING) in states
        assert (AgentState.THINKING, AgentState.STREAMING) in states
        assert (AgentState.STREAMING, AgentState.IDLE) in states

    async def test_stream_deltas_emitted(self) -> None:
        provider = MockLLMProvider()
        callback = TrackingCallback()
        runner = AgentRunner(provider=provider, callback=callback)  # type: ignore[arg-type]
        agent = _make_agent()

        messages = [
            {"role": "system", "content": "You are TestAgent."},
            {"role": "user", "content": "Hello"},
        ]

        await runner.run(agent=agent, messages=messages, api_key="sk-test")
        assert len(callback.deltas) > 0

    async def test_cancel(self) -> None:
        provider = MockLLMProvider()
        runner = AgentRunner(provider=provider)  # type: ignore[arg-type]
        agent = _make_agent()

        messages = [
            {"role": "system", "content": "You are TestAgent."},
            {"role": "user", "content": "Hello"},
        ]

        # Cancel before running
        runner.cancel()

        with pytest.raises(AgentRunError, match="cancelled"):
            await runner.run(agent=agent, messages=messages, api_key="sk-test")


# -- Redaction tests ----------------------------------------------------------


class TestRedaction:
    def test_redact_api_key_field(self) -> None:
        data = {"name": "test", "api_key": "sk-abc123456789"}
        result = redact_payload(data)
        assert result["api_key"] == "***REDACTED***"
        assert result["name"] == "test"

    def test_redact_authorization_header(self) -> None:
        data = {"headers": {"Authorization": "Bearer sk-secret123456"}}
        result = redact_payload(data)
        assert result["headers"]["Authorization"] == "***REDACTED***"

    def test_redact_nested(self) -> None:
        data = {
            "config": {
                "api_key_enc": "encrypted_value",
                "name": "OpenAI",
            }
        }
        result = redact_payload(data)
        assert result["config"]["api_key_enc"] == "***REDACTED***"
        assert result["config"]["name"] == "OpenAI"

    def test_redact_token_field(self) -> None:
        data = {"access_token": "mytoken123", "user": "cole"}
        result = redact_payload(data)
        assert result["access_token"] == "***REDACTED***"
        assert result["user"] == "cole"

    def test_redact_inline_api_key_pattern(self) -> None:
        data = {"message": "Using key sk-abc1234567890xyz for auth"}
        result = redact_payload(data)
        assert "sk-abc1234567890xyz" not in result["message"]
        assert "***REDACTED***" in result["message"]

    def test_redact_list(self) -> None:
        data = [{"secret": "shhh"}, {"name": "visible"}]
        result = redact_payload(data)
        assert result[0]["secret"] == "***REDACTED***"
        assert result[1]["name"] == "visible"

    def test_redact_does_not_mutate_input(self) -> None:
        data = {"api_key": "sk-original"}
        result = redact_payload(data)
        assert data["api_key"] == "sk-original"
        assert result["api_key"] == "***REDACTED***"

    def test_redact_password_field(self) -> None:
        data = {"password": "hunter2", "username": "admin"}
        result = redact_payload(data)
        assert result["password"] == "***REDACTED***"

    def test_redact_preserves_non_sensitive_strings(self) -> None:
        data = {"content": "Hello, how are you?", "role": "user"}
        result = redact_payload(data)
        assert result == data

    def test_redact_bearer_token_in_string(self) -> None:
        data = {"log": "Request with Bearer eyJhbGciOiJIUzI.token.here sent"}
        result = redact_payload(data)
        assert "eyJhbGciOiJIUzI" not in result["log"]
