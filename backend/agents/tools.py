"""Built-in tool dispatch: discover_agents and call_agent with cycle detection."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import structlog

log = structlog.get_logger()

MAX_CALL_DEPTH = 5

# Tool schemas exposed to LLMs
DISCOVER_AGENTS_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "discover_agents",
        "description": "Find other agents in the current sandbox by capability tag or name.",
        "parameters": {
            "type": "object",
            "properties": {
                "capability": {"type": "string", "description": "Capability tag to search for"},
                "name": {"type": "string", "description": "Exact agent name to look up"},
            },
        },
    },
}

CALL_AGENT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "call_agent",
        "description": "Send a message to another agent in the sandbox and receive their response.",
        "parameters": {
            "type": "object",
            "properties": {
                "agent_name": {"type": "string", "description": "Name of the agent to call"},
                "message": {"type": "string", "description": "The message to send"},
            },
            "required": ["agent_name", "message"],
        },
    },
}


def get_tool_schemas(agent_tools: list[str]) -> list[dict[str, Any]]:
    """Return OpenAI-format tool schemas for the agent's enabled tools."""
    schemas: list[dict[str, Any]] = []
    if "discover_agents" in agent_tools:
        schemas.append(DISCOVER_AGENTS_SCHEMA)
    if "call_agent" in agent_tools:
        schemas.append(CALL_AGENT_SCHEMA)
    return schemas


@dataclass
class CallGraph:
    """Tracks the call chain within a single turn for cycle detection and depth limiting."""

    chain: list[str] = field(default_factory=list)

    @property
    def depth(self) -> int:
        return len(self.chain)

    def push(self, agent_name: str) -> None:
        """Add an agent to the call chain. Raises if cycle or depth exceeded."""
        if agent_name in self.chain:
            cycle = self.chain + [agent_name]
            path = " → ".join(cycle)
            raise CycleDetectedError(f"Cycle detected: [{path}]")

        if self.depth >= MAX_CALL_DEPTH:
            raise DepthExceededError(f"Maximum call depth exceeded ({MAX_CALL_DEPTH} hops)")

        self.chain.append(agent_name)

    def pop(self) -> None:
        """Remove the last agent from the call chain."""
        if self.chain:
            self.chain.pop()

    def copy(self) -> CallGraph:
        """Return a copy of the call graph for branching."""
        return CallGraph(chain=list(self.chain))


class CycleDetectedError(Exception):
    """Raised when a call_agent cycle is detected (e.g. A → B → A)."""


class DepthExceededError(Exception):
    """Raised when call_agent chain exceeds the maximum hop limit."""


class ToolExecutionError(Exception):
    """Raised when a tool execution fails."""


async def execute_tool(
    tool_name: str,
    arguments: dict[str, Any],
    session_agents: list[dict[str, Any]],
    call_graph: CallGraph,
    run_agent_fn: Any | None = None,
) -> str:
    """Dispatch a built-in tool call and return the result as a string.

    Args:
        tool_name: The tool to execute (discover_agents or call_agent).
        arguments: The parsed arguments from the LLM tool call.
        session_agents: List of agent dicts in the current sandbox session.
        call_graph: The current call chain for cycle/depth tracking.
        run_agent_fn: Async callable for running an agent turn (for call_agent).
                      Signature: async (agent_name, message, call_graph) -> str

    Returns:
        The tool result as a string to inject into the conversation.
    """
    if tool_name == "discover_agents":
        return _discover_agents(arguments, session_agents)
    elif tool_name == "call_agent":
        return await _call_agent(arguments, session_agents, call_graph, run_agent_fn)
    else:
        raise ToolExecutionError(f"Unknown tool: {tool_name}")


def _discover_agents(arguments: dict[str, Any], session_agents: list[dict[str, Any]]) -> str:
    """Find agents by capability or name."""
    capability = arguments.get("capability", "").strip().lower()
    name = arguments.get("name", "").strip()

    results = []
    for agent in session_agents:
        caps: list[str] = agent.get("capabilities", [])
        agent_name: str = agent.get("name", "")

        if name and agent_name.lower() != name.lower():
            continue
        if capability and capability not in [c.lower() for c in caps]:
            continue

        results.append(
            {
                "name": agent_name,
                "capabilities": caps,
                "model": agent.get("model", ""),
            }
        )

    log.info("discover_agents", query=arguments, results_count=len(results))
    return json.dumps(results)


async def _call_agent(
    arguments: dict[str, Any],
    session_agents: list[dict[str, Any]],
    call_graph: CallGraph,
    run_agent_fn: Any | None,
) -> str:
    """Call another agent and return their response."""
    agent_name = arguments.get("agent_name", "")
    message = arguments.get("message", "")

    if not agent_name or not message:
        return json.dumps({"error": "agent_name and message are required"})

    # Verify agent exists in session
    target = None
    for agent in session_agents:
        if agent.get("name", "").lower() == agent_name.lower():
            target = agent
            break

    if not target:
        return json.dumps({"error": f"Agent '{agent_name}' not found in this session"})

    if run_agent_fn is None:
        return json.dumps({"error": "Agent execution not available in this context"})

    # Push onto call graph (checks for cycles and depth)
    try:
        call_graph.push(agent_name)
    except (CycleDetectedError, DepthExceededError) as exc:
        log.warning("call_agent_blocked", agent=agent_name, reason=str(exc))
        return json.dumps({"error": str(exc)})

    try:
        result = await run_agent_fn(agent_name, message, call_graph)
        log.info("call_agent_completed", caller_chain=call_graph.chain, target=agent_name)
        return result
    except Exception as exc:
        log.warning("call_agent_failed", agent=agent_name, error=str(exc))
        return json.dumps({"error": f"Tool call failed: {exc}. Please try again."})
    finally:
        call_graph.pop()
