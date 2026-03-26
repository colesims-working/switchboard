import { useEffect } from "react";
import { sandbox as sandboxApi } from "../../lib/api";
import { useWebSocket } from "../../hooks/useWebSocket";
import { useCanvasStore } from "../../stores/canvasStore";
import { useSessionStore } from "../../stores/sessionStore";
import { SandboxCanvas } from "./SandboxCanvas";
import { SandboxPresets } from "./SandboxPresets";

export function SandboxView() {
  const { activeSession, setActiveSession } = useSessionStore();
  const { initNode, resetAll } = useCanvasStore();
  useWebSocket(activeSession?.id ?? null);

  // Initialize canvas nodes when session agents change
  useEffect(() => {
    if (!activeSession) return;
    for (const agent of activeSession.agents) {
      initNode({
        id: agent.id,
        agentName: agent.name,
        model: agent.model,
        state: "idle",
        streamPreview: "",
        capabilities: agent.capabilities,
      });
    }
  }, [activeSession, initNode]);

  const handleStop = async () => {
    if (!activeSession) return;
    await sandboxApi.stop(activeSession.id);
    const updated = await sandboxApi.get(activeSession.id);
    setActiveSession(updated);
  };

  const handleReset = async () => {
    if (!activeSession) return;
    await sandboxApi.reset(activeSession.id);
    resetAll();
    const updated = await sandboxApi.get(activeSession.id);
    setActiveSession(updated);
  };

  if (!activeSession) {
    return (
      <div className="panel">
        <SandboxPresets onLaunched={() => {}} />
      </div>
    );
  }

  const placeholder =
    activeSession.mode === "auto_alternate"
      ? "Enter a debate topic..."
      : activeSession.mode === "spontaneous"
        ? "Give them something to talk about..."
        : "Type a message...";

  return (
    <div className="sandbox-view">
      <div className="sandbox-view__toolbar">
        <h2>{activeSession.name}</h2>
        <span className="badge">{activeSession.mode.replace("_", " ")}</span>
        <span className={`badge ${activeSession.status === "paused" ? "badge--danger" : ""}`}>
          {activeSession.status}
        </span>
        <div className="sandbox-view__actions">
          {activeSession.status === "active" && (
            <button className="btn btn-sm" onClick={() => void handleStop()}>
              Stop
            </button>
          )}
          <button className="btn btn-sm" onClick={() => void handleReset()}>
            Reset
          </button>
          <button className="btn btn-sm" onClick={() => setActiveSession(null)}>
            Close
          </button>
        </div>
      </div>
      <SandboxCanvas agents={activeSession.agents} placeholder={placeholder} />
    </div>
  );
}
