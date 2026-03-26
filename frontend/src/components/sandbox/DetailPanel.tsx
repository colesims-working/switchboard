/** Side drawer: node config + effective system prompt + stats + history, error retry. */

import { useState } from "react";
import { sandbox } from "../../lib/api";
import type { Message, SessionAgent } from "../../lib/types";
import { useCanvasStore } from "../../stores/canvasStore";
import { useMessageStore } from "../../stores/messageStore";
import { useSessionStore } from "../../stores/sessionStore";

interface Props {
  selectedAgent: SessionAgent | null;
  onClose: () => void;
}

export function DetailPanel({ selectedAgent, onClose }: Props) {
  const { messages } = useMessageStore();
  const { stats, activeSession } = useSessionStore();
  const canvasNode = useCanvasStore((s) => (selectedAgent ? s.nodes[selectedAgent.name] : null));
  const [retryContent, setRetryContent] = useState("");
  const [retrying, setRetrying] = useState(false);

  if (!selectedAgent) return null;

  const agentMessages = messages.filter(
    (m: Message) => m.from_agent === selectedAgent.name || m.to_agent === selectedAgent.name,
  );
  const errorMessages = agentMessages.filter((m: Message) => m.status === "error");

  // Build effective system prompt: base + tool injection
  const basePrompt = selectedAgent.system_prompt ?? "";
  const hasTools =
    selectedAgent.tools.includes("call_agent") || selectedAgent.tools.includes("discover_agents");
  const toolInjection = hasTools
    ? "\n\nYou are in a sandbox with other agents. Use `discover_agents` to search by capability, and `call_agent` to communicate with them."
    : "";
  const effectivePrompt = basePrompt + toolInjection;

  const handleRetry = async () => {
    if (!activeSession) return;
    setRetrying(true);
    try {
      await sandbox.prompt(activeSession.id, {
        content: retryContent || "Retry",
        to_agent: selectedAgent.name,
      });
    } catch {
      // handled by WS events
    } finally {
      setRetrying(false);
      setRetryContent("");
    }
  };

  const agentTokensIn = agentMessages.reduce((sum, m) => sum + (m.tokens_in ?? 0), 0);
  const agentTokensOut = agentMessages.reduce((sum, m) => sum + (m.tokens_out ?? 0), 0);

  return (
    <div className="detail-panel">
      <div className="detail-panel__header">
        <h3>{selectedAgent.name}</h3>
        <button className="btn-close" onClick={onClose}>
          &times;
        </button>
      </div>

      {/* Agent config */}
      <div className="detail-panel__section">
        <h4>Configuration</h4>
        <div className="detail-kv">
          <span>Model:</span>
          <span>{selectedAgent.model}</span>
        </div>
        <div className="detail-kv">
          <span>State:</span>
          <span>{canvasNode?.state ?? "idle"}</span>
        </div>
        {selectedAgent.tools.length > 0 && (
          <div className="detail-kv">
            <span>Tools:</span>
            <span>{selectedAgent.tools.join(", ")}</span>
          </div>
        )}
        {selectedAgent.capabilities.length > 0 && (
          <div className="detail-kv">
            <span>Capabilities:</span>
            <span>{selectedAgent.capabilities.join(", ")}</span>
          </div>
        )}
      </div>

      {/* Effective system prompt */}
      <div className="detail-panel__section">
        <h4>Effective System Prompt</h4>
        <pre className="detail-panel__prompt">{effectivePrompt || "(none)"}</pre>
        {hasTools && (
          <p className="muted" style={{ marginTop: 4 }}>
            Includes auto-injected tool instructions
          </p>
        )}
      </div>

      {/* Stats */}
      <div className="detail-panel__section">
        <h4>Session Stats</h4>
        <div className="detail-kv">
          <span>Messages:</span>
          <span>{agentMessages.length}</span>
        </div>
        <div className="detail-kv">
          <span>Tokens in:</span>
          <span>{agentTokensIn.toLocaleString()}</span>
        </div>
        <div className="detail-kv">
          <span>Tokens out:</span>
          <span>{agentTokensOut.toLocaleString()}</span>
        </div>
        {stats && (
          <div className="detail-kv">
            <span>Avg Latency:</span>
            <span>{stats.avg_latency_ms}ms</span>
          </div>
        )}
      </div>

      {/* Error view with retry */}
      {errorMessages.length > 0 && (
        <div className="detail-panel__section detail-panel__errors">
          <h4>Errors</h4>
          {errorMessages.map((m: Message) => (
            <div key={m.id} className="detail-error">
              <p className="detail-error__msg">{m.content ?? "Agent failed"}</p>
              <div className="detail-error__actions">
                <button
                  className="btn btn-sm btn-primary"
                  onClick={() => void handleRetry()}
                  disabled={retrying}
                >
                  {retryContent ? "Edit & Retry" : "Retry"}
                </button>
                <input
                  type="text"
                  className="detail-error__edit"
                  placeholder="New prompt (optional)"
                  value={retryContent}
                  onChange={(e) => setRetryContent(e.target.value)}
                />
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Message history */}
      <div className="detail-panel__section">
        <h4>History</h4>
        <div className="detail-panel__messages">
          {agentMessages.length === 0 && <p className="muted">No messages yet.</p>}
          {agentMessages.map((m: Message) => (
            <div
              key={m.id}
              className={`detail-msg detail-msg--${m.from_type} ${m.status === "error" ? "detail-msg--error" : ""}`}
            >
              <div className="detail-msg__header">
                <span>{m.from_agent ?? "user"}</span>
                {m.latency_ms != null && <span className="muted">{m.latency_ms}ms</span>}
              </div>
              <p className="detail-msg__content">{m.content}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
