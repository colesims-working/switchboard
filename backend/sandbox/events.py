"""WebSocket event stream: per-session queue, ordering guarantee, backpressure."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import structlog
from fastapi import WebSocket, WebSocketDisconnect

from backend.agents.runtime import AgentState, StateCallback
from backend.sandbox.orchestrator import metrics

log = structlog.get_logger()

_MAX_QUEUE_SIZE = 1000

# Event types that must never be dropped (state-change events)
_STATE_EVENTS = frozenset(
    {
        "message.sent",
        "message.received",
        "agent.thinking",
        "agent.state_change",
        "agent.stream_done",
        "agent.stream_interrupted",
        "agent.error",
        "agent.failed",
        "tool.called",
        "tool.result",
        "session.budget_warning",
        "session.budget_reached",
        "session.paused",
        "alternate.turn",
        "spontaneous.next",
    }
)

# Droppable event types under backpressure
_DROPPABLE_EVENTS = frozenset({"agent.stream"})


class EventQueue:
    """Per-session async event queue with ordering guarantee and backpressure.

    - Max 1000 events in queue.
    - State-change events are never dropped.
    - agent.stream deltas are dropped if queue is full; one agent.stream_interrupted is emitted.
    """

    def __init__(self, session_id: str):
        self.session_id = session_id
        # Unbounded internal queue — we enforce the size limit ourselves.
        # This allows state events and stream_interrupted to always be enqueued.
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._logical_size = 0  # Tracks count for backpressure decisions
        self._interrupted_agents: set[str] = set()
        self._closed = False

    def emit(self, event: dict[str, Any]) -> None:
        """Add event to the queue. Applies backpressure for droppable events."""
        if self._closed:
            return

        event_type = event.get("type", "")

        if self._logical_size >= _MAX_QUEUE_SIZE:  # noqa: SIM102
            if event_type in _DROPPABLE_EVENTS:
                agent = event.get("agent", "")
                if agent not in self._interrupted_agents:
                    self._interrupted_agents.add(agent)
                    # Enqueue the interruption event (always succeeds — unbounded queue)
                    self._queue.put_nowait(
                        {
                            "type": "agent.stream_interrupted",
                            "agent": agent,
                            "request_id": event.get("request_id", ""),
                        }
                    )
                    self._logical_size += 1
                return  # Drop the stream delta

            # State events are always accepted even over the limit

        self._queue.put_nowait(event)
        self._logical_size += 1

        # Clear interrupted flag when we successfully enqueue a stream delta
        if event_type == "agent.stream":
            self._interrupted_agents.discard(event.get("agent", ""))

    async def get(self) -> dict[str, Any]:
        """Get next event from queue (blocks until available)."""
        event = await self._queue.get()
        self._logical_size = max(0, self._logical_size - 1)
        return event

    def close(self) -> None:
        """Mark queue as closed; emit will no-op."""
        self._closed = True

    @property
    def qsize(self) -> int:
        return self._queue.qsize()

    @property
    def is_full(self) -> bool:
        return self._logical_size >= _MAX_QUEUE_SIZE

    @property
    def is_closed(self) -> bool:
        return self._closed


# -- Per-session queue registry -----------------------------------------------


class EventQueueRegistry:
    """Manages EventQueues per session. Multiple WebSocket clients can share a queue."""

    def __init__(self) -> None:
        self._queues: dict[str, list[EventQueue]] = {}

    def create(self, session_id: str) -> EventQueue:
        """Create a new queue for a WebSocket connection to this session."""
        q = EventQueue(session_id)
        self._queues.setdefault(session_id, []).append(q)
        return q

    def remove(self, session_id: str, queue: EventQueue) -> None:
        """Remove a queue when a WebSocket disconnects."""
        queue.close()
        queues = self._queues.get(session_id, [])
        if queue in queues:
            queues.remove(queue)
        if not queues:
            self._queues.pop(session_id, None)

    def broadcast(self, session_id: str, event: dict[str, Any]) -> None:
        """Emit event to all queues for a session."""
        for q in self._queues.get(session_id, []):
            q.emit(event)

    def has_listeners(self, session_id: str) -> bool:
        return bool(self._queues.get(session_id))

    def close_all(self, session_id: str) -> None:
        """Close all queues for a session."""
        for q in self._queues.get(session_id, []):
            q.close()
        self._queues.pop(session_id, None)

    def close_everything(self) -> int:
        """Close all queues across all sessions. Returns count."""
        count = 0
        for queues in self._queues.values():
            for q in queues:
                q.close()
                count += 1
        self._queues.clear()
        return count


# Singleton
event_queues = EventQueueRegistry()


# -- EventCallback: bridges runtime → event queue -----------------------------


class EventCallback(StateCallback):
    """StateCallback implementation that emits events to the per-session event queue."""

    def __init__(self, session_id: str):
        self.session_id = session_id

    def _emit(self, event: dict[str, Any]) -> None:
        event_queues.broadcast(self.session_id, event)

    async def on_state_change(self, agent_name: str, from_state: AgentState, to_state: AgentState) -> None:
        self._emit(
            {
                "type": "agent.state_change",
                "agent": agent_name,
                "from_state": from_state.value,
                "to_state": to_state.value,
            }
        )

        # Emit specific events for key transitions
        if to_state == AgentState.THINKING:
            self._emit(
                {
                    "type": "agent.thinking",
                    "agent": agent_name,
                    "request_id": "",
                }
            )

    async def on_stream_delta(self, agent_name: str, delta: str, request_id: str) -> None:
        self._emit(
            {
                "type": "agent.stream",
                "agent": agent_name,
                "delta": delta,
                "request_id": request_id,
            }
        )

    async def on_tool_called(self, agent_name: str, tool: str, args: dict[str, Any], request_id: str) -> None:
        self._emit(
            {
                "type": "tool.called",
                "agent": agent_name,
                "tool": tool,
                "args": args,
                "request_id": request_id,
            }
        )

    async def on_tool_result(self, agent_name: str, tool: str, result: str, request_id: str) -> None:
        self._emit(
            {
                "type": "tool.result",
                "agent": agent_name,
                "tool": tool,
                "result": result,
                "request_id": request_id,
            }
        )

    async def on_error(self, agent_name: str, error: str, request_id: str, retry: int | None = None) -> None:
        self._emit(
            {
                "type": "agent.error",
                "agent": agent_name,
                "error": error,
                "request_id": request_id,
                "retry": retry,
            }
        )

    # -- High-level events emitted by the orchestrator, not the runtime -------

    def emit_message_sent(
        self, from_type: str, to_agent: str, content: str, request_id: str, from_agent: str | None = None
    ) -> None:
        self._emit(
            {
                "type": "message.sent",
                "from": from_agent or from_type,
                "to": to_agent,
                "content": content,
                "request_id": request_id,
            }
        )

    def emit_message_received(
        self,
        from_agent: str,
        to: str,
        content: str,
        request_id: str,
        latency_ms: float,
        tokens_in: int,
        tokens_out: int,
    ) -> None:
        self._emit(
            {
                "type": "message.received",
                "from": from_agent,
                "to": to,
                "content": content,
                "request_id": request_id,
                "latency_ms": latency_ms,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
            }
        )

    def emit_stream_done(self, agent_name: str, request_id: str) -> None:
        self._emit(
            {
                "type": "agent.stream_done",
                "agent": agent_name,
                "request_id": request_id,
            }
        )

    def emit_agent_failed(self, agent_name: str, error: str, request_id: str, message_id: str = "") -> None:
        self._emit(
            {
                "type": "agent.failed",
                "agent": agent_name,
                "error": error,
                "request_id": request_id,
                "message_id": message_id,
            }
        )

    def emit_budget_warning(self, tokens_used: int, token_budget: int) -> None:
        self._emit(
            {
                "type": "session.budget_warning",
                "tokens_used": tokens_used,
                "token_budget": token_budget,
                "percent": round(tokens_used / max(token_budget, 1) * 100, 1),
            }
        )

    def emit_budget_reached(self, tokens_used: int, token_budget: int) -> None:
        self._emit(
            {
                "type": "session.budget_reached",
                "tokens_used": tokens_used,
                "token_budget": token_budget,
            }
        )

    def emit_session_paused(self, reason: str) -> None:
        self._emit(
            {
                "type": "session.paused",
                "reason": reason,
            }
        )

    def emit_alternate_turn(self, round_num: int, max_rounds: int, current_agent: str, next_agent: str) -> None:
        self._emit(
            {
                "type": "alternate.turn",
                "round": round_num,
                "max_rounds": max_rounds,
                "current_agent": current_agent,
                "next_agent": next_agent,
            }
        )

    def emit_spontaneous_next(self, selected_agent: str, method: str, turn: int, max_turns: int) -> None:
        self._emit(
            {
                "type": "spontaneous.next",
                "selected_agent": selected_agent,
                "method": method,
                "turn": turn,
                "max_turns": max_turns,
            }
        )


# -- WebSocket handler --------------------------------------------------------


async def websocket_handler(websocket: WebSocket, session_id: str) -> None:
    """Handle a WebSocket connection for event streaming."""
    await websocket.accept()
    metrics.ws_connect()

    queue = event_queues.create(session_id)
    log.info("ws_connected", session=session_id)

    try:
        while not queue.is_closed:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=30.0)
                await websocket.send_text(json.dumps(event))
            except TimeoutError:
                # Send keepalive ping
                try:
                    await websocket.send_text(json.dumps({"type": "ping"}))
                except Exception:
                    break
            except WebSocketDisconnect:
                break
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        log.warning("ws_error", session=session_id, error=str(exc))
    finally:
        event_queues.remove(session_id, queue)
        metrics.ws_disconnect()
        log.info("ws_disconnected", session=session_id)
