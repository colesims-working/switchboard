/** Sandbox presets: Debate Club and Spontaneous Chat. */

import { useState } from "react";
import { agents as agentsApi, sandbox as sandboxApi } from "../../lib/api";
import { useSessionStore } from "../../stores/sessionStore";
import { useCanvasStore } from "../../stores/canvasStore";

const DEBATE_AGENTS = [
  {
    name: "Advocate",
    system_prompt:
      "You are a skilled debater who argues IN FAVOR of the given topic. Be persuasive, cite reasoning, and directly address counterarguments.",
    temperature: 0.7,
  },
  {
    name: "Skeptic",
    system_prompt:
      "You are a skilled debater who argues AGAINST the given topic. Be critical, find weaknesses, and challenge assumptions.",
    temperature: 0.7,
  },
];

const SPONTANEOUS_AGENTS = [
  {
    name: "Philosopher",
    system_prompt:
      "You are a thoughtful philosopher. You explore ideas deeply, ask probing questions, and think in abstractions. You connect topics to larger existential and ethical themes.",
    temperature: 0.8,
  },
  {
    name: "Pragmatist",
    system_prompt:
      "You are a practical problem-solver. You focus on actionable solutions, real-world constraints, and concrete outcomes. You push conversations toward decisions and next steps.",
    temperature: 0.6,
  },
  {
    name: "Wildcard",
    system_prompt:
      "You are creative and unpredictable. You make unexpected connections, challenge assumptions with humor, and introduce surprising perspectives. You keep the conversation from getting stale.",
    temperature: 1.0,
  },
];

interface Props {
  onLaunched: () => void;
}

export function SandboxPresets({ onLaunched }: Props) {
  const { endpoints, setActiveSession } = useSessionStore();
  const { initNode } = useCanvasStore();
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const firstEndpoint = endpoints[0];

  const launchPreset = async (
    presetName: string,
    agentDefs: { name: string; system_prompt: string; temperature: number }[],
    mode: string,
  ) => {
    if (!firstEndpoint) {
      setError("Add an endpoint first before using presets.");
      return;
    }

    setLoading(presetName);
    setError(null);

    try {
      // Create agents
      const createdIds: string[] = [];
      for (const def of agentDefs) {
        try {
          const agent = await agentsApi.create({
            name: def.name,
            endpoint_id: firstEndpoint.id,
            model: firstEndpoint.models[0] ?? "gpt-4o",
            system_prompt: def.system_prompt,
            temperature: def.temperature,
          });
          createdIds.push(agent.id);

          // Init canvas node
          initNode({
            id: agent.id,
            agentName: agent.name,
            model: agent.model,
            state: "idle",
            streamPreview: "",
            capabilities: [],
          });
        } catch (e) {
          // Agent might already exist — try to find it
          const existing = await agentsApi.list();
          const found = existing.find((a) => a.name === def.name);
          if (found) {
            createdIds.push(found.id);
            initNode({
              id: found.id,
              agentName: found.name,
              model: found.model,
              state: "idle",
              streamPreview: "",
              capabilities: found.capabilities,
            });
          } else {
            throw e;
          }
        }
      }

      // Create session
      const session = await sandboxApi.create({
        name: presetName,
        mode,
      });

      // Add agents to session
      await sandboxApi.addAgents(session.id, createdIds);

      // Refresh session to get agents
      const updated = await sandboxApi.get(session.id);
      setActiveSession(updated);
      onLaunched();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to launch preset");
    } finally {
      setLoading(null);
    }
  };

  return (
    <div className="presets">
      <h3>Quick Start Presets</h3>
      {error && <div className="error-banner">{error}</div>}
      {!firstEndpoint && (
        <p className="muted">Add an endpoint in the Endpoints view to use presets.</p>
      )}

      <div className="preset-cards">
        <div className="preset-card">
          <h4>Debate Club</h4>
          <p className="preset-desc">
            Two agents debate a topic. Advocate argues in favor, Skeptic argues against.
            Auto-alternating turns.
          </p>
          <div className="preset-agents">
            {DEBATE_AGENTS.map((a) => (
              <span key={a.name} className="badge">
                {a.name}
              </span>
            ))}
          </div>
          <p className="preset-suggest">Try: &quot;Should remote work be mandatory?&quot;</p>
          <div className="preset-meta">
            <span className="muted">Mode: auto_alternate</span>
            <span className="muted">10 rounds</span>
          </div>
          <button
            className="btn btn-primary"
            disabled={!firstEndpoint || loading !== null}
            onClick={() => void launchPreset("Debate Club", DEBATE_AGENTS, "auto_alternate")}
          >
            {loading === "Debate Club" ? "Launching..." : "Launch Debate Club"}
          </button>
        </div>

        <div className="preset-card">
          <h4>Spontaneous Chat</h4>
          <p className="preset-desc">
            Three agents with distinct personalities chat freely. No fixed turn order — the
            orchestrator picks who speaks next.
          </p>
          <div className="preset-agents">
            {SPONTANEOUS_AGENTS.map((a) => (
              <span key={a.name} className="badge">
                {a.name}
              </span>
            ))}
          </div>
          <p className="preset-suggest">Try: &quot;What&apos;s the future of AI safety?&quot;</p>
          <div className="preset-meta">
            <span className="muted">Mode: spontaneous</span>
            <span className="muted">20 turns</span>
          </div>
          <button
            className="btn btn-primary"
            disabled={!firstEndpoint || loading !== null}
            onClick={() => void launchPreset("Spontaneous Chat", SPONTANEOUS_AGENTS, "spontaneous")}
          >
            {loading === "Spontaneous Chat" ? "Launching..." : "Launch Spontaneous Chat"}
          </button>
        </div>
      </div>
    </div>
  );
}
