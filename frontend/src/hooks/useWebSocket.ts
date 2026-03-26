/** WebSocket hook with exponential backoff reconnection and /state hydration. */

import { useEffect, useRef } from "react";
import { sandbox } from "../lib/api";
import { showToast } from "../lib/toast";
import type { WSEvent } from "../lib/types";
import { useCanvasStore } from "../stores/canvasStore";
import { useMessageStore } from "../stores/messageStore";
import { useSessionStore } from "../stores/sessionStore";

const MAX_BACKOFF = 30_000;
const INITIAL_BACKOFF = 1_000;

export function useWebSocket(sessionId: string | null) {
  const wsRef = useRef<WebSocket | null>(null);

  // Use refs for store actions to avoid re-triggering the effect
  const storeRefs = useRef({
    updateNodeState: useCanvasStore.getState().updateNodeState,
    updateStreamPreview: useCanvasStore.getState().updateStreamPreview,
    clearStreamPreview: useCanvasStore.getState().clearStreamPreview,
    addMessage: useMessageStore.getState().addMessage,
    setMessages: useMessageStore.getState().setMessages,
    setStats: useSessionStore.getState().setStats,
  });

  useEffect(() => {
    // Keep refs current
    storeRefs.current = {
      updateNodeState: useCanvasStore.getState().updateNodeState,
      updateStreamPreview: useCanvasStore.getState().updateStreamPreview,
      clearStreamPreview: useCanvasStore.getState().clearStreamPreview,
      addMessage: useMessageStore.getState().addMessage,
      setMessages: useMessageStore.getState().setMessages,
      setStats: useSessionStore.getState().setStats,
    };
  });

  useEffect(() => {
    if (!sessionId) return;

    let backoff = INITIAL_BACKOFF;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let cancelled = false;

    async function hydrate(id: string) {
      try {
        const state = await sandbox.state(id);
        if (!cancelled) {
          storeRefs.current.setMessages(state.messages);
          storeRefs.current.setStats(state.stats);
        }
      } catch {
        // hydration failed — will retry on next reconnect
      }
    }

    function handleEvent(event: WSEvent) {
      const s = storeRefs.current;
      switch (event.type) {
        case "agent.thinking":
          s.updateNodeState(event.agent as string, "thinking");
          break;
        case "agent.state_change":
          s.updateNodeState(
            event.agent as string,
            event.to_state as "idle" | "thinking" | "streaming" | "tool_executing" | "error",
          );
          break;
        case "agent.stream":
          s.updateStreamPreview(event.agent as string, event.delta as string);
          break;
        case "agent.stream_done":
          s.clearStreamPreview(event.agent as string);
          s.updateNodeState(event.agent as string, "idle");
          break;
        case "agent.stream_interrupted":
          s.updateNodeState(event.agent as string, "streaming");
          break;
        case "message.received":
          s.addMessage({
            id: 0,
            session_id: "",
            request_id: event.request_id as string,
            from_type: "agent",
            from_agent: event.from as string,
            to_agent: event.to as string,
            content: event.content as string,
            tokens_in: event.tokens_in as number,
            tokens_out: event.tokens_out as number,
            latency_ms: event.latency_ms as number,
            status: "success",
            timestamp: new Date().toISOString(),
          });
          break;
        case "agent.error":
          s.updateNodeState(event.agent as string, "error");
          showToast(`${event.agent}: ${event.error}`, "error");
          break;
        case "agent.failed":
          s.updateNodeState(event.agent as string, "error");
          s.addMessage({
            id: 0,
            session_id: "",
            request_id: (event.request_id as string) ?? "",
            from_type: "agent",
            from_agent: event.agent as string,
            to_agent: "user",
            content: event.error as string,
            tokens_in: 0,
            tokens_out: 0,
            latency_ms: null,
            status: "error",
            timestamp: new Date().toISOString(),
          });
          showToast(`${event.agent} failed: ${event.error}`, "error");
          break;
        case "session.budget_warning":
          s.setStats({
            total_messages: 0,
            tokens_used: event.tokens_used as number,
            token_budget: event.token_budget as number,
            budget_percent: (event.percent as number) ?? 80,
            avg_latency_ms: 0,
          });
          showToast(
            `Budget warning: ${event.percent}% used (${event.tokens_used}/${event.token_budget} tokens)`,
            "warning",
          );
          break;
        case "session.budget_reached":
          s.setStats({
            total_messages: 0,
            tokens_used: event.tokens_used as number,
            token_budget: event.token_budget as number,
            budget_percent: 100,
            avg_latency_ms: 0,
          });
          showToast("Token budget reached. Session paused.", "error");
          break;
        case "session.paused":
          showToast(`Session paused: ${event.reason}`, "warning");
          break;
        case "alternate.turn":
          // Could update a round counter in the future
          break;
        case "spontaneous.next":
          // Could highlight next speaker in the future
          break;
        case "tool.called":
        case "tool.result":
          // Tool events visible in detail panel via message history
          break;
        case "ping":
          break;
      }
    }

    function connect(id: string) {
      if (cancelled) return;
      if (wsRef.current?.readyState === WebSocket.OPEN) return;

      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${protocol}//${window.location.host}/api/v1/sandbox/${id}/events`);

      ws.onopen = () => {
        backoff = INITIAL_BACKOFF;
        void hydrate(id);
      };

      ws.onmessage = (e) => {
        try {
          handleEvent(JSON.parse(e.data) as WSEvent);
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        wsRef.current = null;
        if (cancelled) return;
        const delay = backoff;
        backoff = Math.min(backoff * 2, MAX_BACKOFF);
        reconnectTimer = setTimeout(() => connect(id), delay);
      };

      ws.onerror = () => ws.close();

      wsRef.current = ws;
    }

    connect(sessionId);

    return () => {
      cancelled = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [sessionId]);

  return wsRef;
}
