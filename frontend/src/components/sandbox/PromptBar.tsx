/** Bottom bar: agent selector, message input, send button. */

import { useState } from "react";
import { sandbox } from "../../lib/api";
import type { SessionAgent } from "../../lib/types";
import { useSessionStore } from "../../stores/sessionStore";

interface Props {
  agents: SessionAgent[];
  placeholder?: string;
}

export function PromptBar({ agents, placeholder }: Props) {
  const { activeSession } = useSessionStore();
  const [content, setContent] = useState("");
  const [targetAgent, setTargetAgent] = useState(agents[0]?.name ?? "");
  const [sending, setSending] = useState(false);

  const handleSend = async () => {
    if (!content.trim() || !activeSession) return;
    setSending(true);
    try {
      await sandbox.prompt(activeSession.id, {
        content: content.trim(),
        to_agent: targetAgent || undefined,
      });
      setContent("");
    } catch {
      // error handled via WebSocket events
    } finally {
      setSending(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    }
  };

  return (
    <div className="prompt-bar">
      {agents.length > 1 && (
        <select
          className="prompt-bar__agent"
          value={targetAgent}
          onChange={(e) => setTargetAgent(e.target.value)}
        >
          {agents.map((a) => (
            <option key={a.id} value={a.name}>
              {a.name}
            </option>
          ))}
        </select>
      )}
      <input
        className="prompt-bar__input"
        type="text"
        value={content}
        onChange={(e) => setContent(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder={placeholder ?? "Type a message..."}
        disabled={sending || activeSession?.status !== "active"}
      />
      <button
        className="btn btn-primary prompt-bar__send"
        onClick={() => void handleSend()}
        disabled={sending || !content.trim() || activeSession?.status !== "active"}
      >
        {sending ? "..." : "Send"}
      </button>
    </div>
  );
}
