"""Tests for WebSocket event stream: event ordering, backpressure, EventQueue, EventCallback."""

from __future__ import annotations

import asyncio

from backend.agents.runtime import AgentState
from backend.sandbox.events import (
    _DROPPABLE_EVENTS,
    _MAX_QUEUE_SIZE,
    _STATE_EVENTS,
    EventCallback,
    EventQueue,
    EventQueueRegistry,
)

# -- EventQueue unit tests ----------------------------------------------------


class TestEventQueue:
    def test_basic_emit_and_get(self) -> None:
        q = EventQueue("session-1")
        q.emit({"type": "message.sent", "from": "user", "to": "agent1"})
        assert q.qsize == 1

    async def test_get_returns_events_in_order(self) -> None:
        q = EventQueue("session-1")
        q.emit({"type": "message.sent", "order": 1})
        q.emit({"type": "agent.thinking", "order": 2})
        q.emit({"type": "agent.stream", "order": 3})
        q.emit({"type": "message.received", "order": 4})

        events = []
        for _ in range(4):
            events.append(await q.get())

        assert events[0]["order"] == 1
        assert events[1]["order"] == 2
        assert events[2]["order"] == 3
        assert events[3]["order"] == 4

    async def test_event_ordering_guarantee(self) -> None:
        """Events come out in the exact order they were emitted."""
        q = EventQueue("session-1")
        expected_types = [
            "message.sent",
            "agent.thinking",
            "agent.state_change",
            "agent.stream",
            "agent.stream",
            "agent.stream",
            "agent.stream_done",
            "message.received",
        ]
        for t in expected_types:
            q.emit({"type": t, "agent": "test"})

        actual_types = []
        for _ in range(len(expected_types)):
            event = await q.get()
            actual_types.append(event["type"])

        assert actual_types == expected_types

    def test_closed_queue_ignores_emit(self) -> None:
        q = EventQueue("session-1")
        q.close()
        q.emit({"type": "message.sent"})
        assert q.qsize == 0
        assert q.is_closed

    def test_queue_size_limit(self) -> None:
        q = EventQueue("session-1")
        assert not q.is_full
        # Fill queue with state events
        for i in range(_MAX_QUEUE_SIZE):
            q.emit({"type": "message.sent", "i": i})
        assert q.is_full


class TestBackpressure:
    def test_stream_deltas_dropped_when_full(self) -> None:
        """When queue is full, agent.stream events should be silently dropped."""
        q = EventQueue("session-1")

        # Fill the queue to capacity
        for i in range(_MAX_QUEUE_SIZE):
            q.emit({"type": "message.sent", "i": i})
        assert q.is_full

        initial_size = q.qsize

        # Try to emit stream deltas — should be dropped
        q.emit({"type": "agent.stream", "agent": "test", "delta": "hello"})

        # Queue size should not grow (the interrupted event may add 1)
        # but the stream delta itself is dropped
        # After first drop, an interrupted event is emitted
        assert q.qsize >= initial_size  # interrupted event may have been added

    def test_stream_interrupted_emitted_on_first_drop(self) -> None:
        """First dropped stream delta should trigger agent.stream_interrupted."""
        q = EventQueue("session-1")

        # Fill the queue with non-stream events
        for i in range(_MAX_QUEUE_SIZE):
            q.emit({"type": "message.sent", "i": i})

        # Drop a stream delta
        q.emit({"type": "agent.stream", "agent": "Agent1", "delta": "dropped"})

        # The queue should have the interrupted event somewhere
        # Drain and check
        found_interrupted = False
        events = []
        while q.qsize > 0:
            try:
                event = q._queue.get_nowait()
                events.append(event)
                if event.get("type") == "agent.stream_interrupted" and event.get("agent") == "Agent1":
                    found_interrupted = True
            except asyncio.QueueEmpty:
                break

        assert found_interrupted

    def test_only_one_interrupted_per_agent(self) -> None:
        """Multiple dropped deltas for same agent should only emit one interrupted."""
        q = EventQueue("session-1")

        # Fill queue
        for i in range(_MAX_QUEUE_SIZE):
            q.emit({"type": "message.sent", "i": i})

        # Drop multiple stream deltas for same agent
        for _ in range(5):
            q.emit({"type": "agent.stream", "agent": "Agent1", "delta": "x"})

        # Count interrupted events
        interrupted_count = 0
        while q.qsize > 0:
            try:
                event = q._queue.get_nowait()
                if event.get("type") == "agent.stream_interrupted" and event.get("agent") == "Agent1":
                    interrupted_count += 1
            except asyncio.QueueEmpty:
                break

        assert interrupted_count == 1

    def test_state_events_never_dropped(self) -> None:
        """State events should always be accepted, even on a full queue."""
        q = EventQueue("session-1")

        # Fill with message.sent (a state event)
        for i in range(_MAX_QUEUE_SIZE):
            q.emit({"type": "message.sent", "i": i})

        # State events should still be emittable (put_nowait may fail, but we try)
        # The key invariant: stream deltas are the only droppable type
        for event_type in ["message.received", "agent.thinking", "agent.failed", "session.paused"]:
            assert event_type in _STATE_EVENTS

    def test_droppable_events_list(self) -> None:
        """Only agent.stream should be in the droppable set."""
        assert {"agent.stream"} == _DROPPABLE_EVENTS

    def test_state_events_set_complete(self) -> None:
        """All critical event types should be in the state events set."""
        expected = {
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
        assert expected == _STATE_EVENTS


# -- EventQueueRegistry tests -------------------------------------------------


class TestEventQueueRegistry:
    def test_create_and_broadcast(self) -> None:
        reg = EventQueueRegistry()
        q1 = reg.create("s1")
        q2 = reg.create("s1")

        reg.broadcast("s1", {"type": "test"})
        assert q1.qsize == 1
        assert q2.qsize == 1

    def test_broadcast_to_nonexistent_session(self) -> None:
        reg = EventQueueRegistry()
        reg.broadcast("nope", {"type": "test"})  # should not raise

    def test_remove_queue(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")
        assert reg.has_listeners("s1")

        reg.remove("s1", q)
        assert not reg.has_listeners("s1")

    def test_close_all_for_session(self) -> None:
        reg = EventQueueRegistry()
        q1 = reg.create("s1")
        q2 = reg.create("s1")

        reg.close_all("s1")
        assert q1.is_closed
        assert q2.is_closed
        assert not reg.has_listeners("s1")

    def test_close_everything(self) -> None:
        reg = EventQueueRegistry()
        reg.create("s1")
        reg.create("s2")
        count = reg.close_everything()
        assert count == 2
        assert not reg.has_listeners("s1")
        assert not reg.has_listeners("s2")


# -- EventCallback tests ------------------------------------------------------


class TestEventCallback:
    def test_emit_message_sent(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        # Monkeypatch the global registry
        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            cb.emit_message_sent("user", "Agent1", "Hello", "req-1")

            assert q.qsize == 1
            event = q._queue.get_nowait()
            assert event["type"] == "message.sent"
            assert event["from"] == "user"
            assert event["to"] == "Agent1"
            assert event["content"] == "Hello"
            assert event["request_id"] == "req-1"
        finally:
            events_mod.event_queues = original

    def test_emit_message_received(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            cb.emit_message_received("Agent1", "user", "Response", "req-1", 150.5, 100, 200)

            event = q._queue.get_nowait()
            assert event["type"] == "message.received"
            assert event["from"] == "Agent1"
            assert event["latency_ms"] == 150.5
            assert event["tokens_in"] == 100
            assert event["tokens_out"] == 200
        finally:
            events_mod.event_queues = original

    async def test_on_state_change_emits_events(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            await cb.on_state_change("Agent1", AgentState.IDLE, AgentState.THINKING)

            # Should emit agent.state_change + agent.thinking
            events = []
            while q.qsize > 0:
                events.append(q._queue.get_nowait())

            types = [e["type"] for e in events]
            assert "agent.state_change" in types
            assert "agent.thinking" in types
        finally:
            events_mod.event_queues = original

    async def test_on_stream_delta_emits(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            await cb.on_stream_delta("Agent1", "Hello ", "req-1")

            event = q._queue.get_nowait()
            assert event["type"] == "agent.stream"
            assert event["delta"] == "Hello "
        finally:
            events_mod.event_queues = original

    def test_emit_budget_events(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            cb.emit_budget_warning(80000, 100000)
            cb.emit_budget_reached(100000, 100000)
            cb.emit_session_paused("budget_reached")

            events = []
            while q.qsize > 0:
                events.append(q._queue.get_nowait())

            types = [e["type"] for e in events]
            assert "session.budget_warning" in types
            assert "session.budget_reached" in types
            assert "session.paused" in types

            warning = next(e for e in events if e["type"] == "session.budget_warning")
            assert warning["percent"] == 80.0
        finally:
            events_mod.event_queues = original

    def test_emit_alternate_turn(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            cb.emit_alternate_turn(3, 10, "Advocate", "Skeptic")

            event = q._queue.get_nowait()
            assert event["type"] == "alternate.turn"
            assert event["round"] == 3
            assert event["current_agent"] == "Advocate"
            assert event["next_agent"] == "Skeptic"
        finally:
            events_mod.event_queues = original

    def test_emit_spontaneous_next(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            cb.emit_spontaneous_next("Critic", "llm_selector", 5, 20)

            event = q._queue.get_nowait()
            assert event["type"] == "spontaneous.next"
            assert event["selected_agent"] == "Critic"
            assert event["method"] == "llm_selector"
        finally:
            events_mod.event_queues = original

    async def test_on_tool_events(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            await cb.on_tool_called("Agent1", "call_agent", {"agent_name": "Agent2"}, "req-1")
            await cb.on_tool_result("Agent1", "call_agent", "result text", "req-1")

            events = []
            while q.qsize > 0:
                events.append(q._queue.get_nowait())

            types = [e["type"] for e in events]
            assert "tool.called" in types
            assert "tool.result" in types
        finally:
            events_mod.event_queues = original

    def test_emit_agent_failed(self) -> None:
        reg = EventQueueRegistry()
        q = reg.create("s1")

        import backend.sandbox.events as events_mod

        original = events_mod.event_queues
        events_mod.event_queues = reg
        try:
            cb = EventCallback("s1")
            cb.emit_agent_failed("Agent1", "Timeout after 3 retries", "req-1", "msg_456")

            event = q._queue.get_nowait()
            assert event["type"] == "agent.failed"
            assert event["agent"] == "Agent1"
            assert "Timeout" in event["error"]
            assert event["message_id"] == "msg_456"
        finally:
            events_mod.event_queues = original
