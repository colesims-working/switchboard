import { useCallback, useEffect, useState } from "react";
import { agents as api } from "../../lib/api";
import type { Agent } from "../../lib/types";
import { useSessionStore } from "../../stores/sessionStore";
import { AgentBuilder } from "./AgentBuilder";
import { TestAgentModal } from "./TestAgentModal";

export function AgentLibrary() {
  const { agents, setAgents, removeAgent } = useSessionStore();
  const [showBuilder, setShowBuilder] = useState(false);
  const [testAgent, setTestAgent] = useState<Agent | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const list = await api.list();
      setAgents(list);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load agents");
    }
  }, [setAgents]);

  useEffect(() => {
    let cancelled = false;
    api
      .list()
      .then((list) => {
        if (!cancelled) setAgents(list);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [setAgents]);

  const handleDelete = async (id: string) => {
    try {
      await api.delete(id);
      removeAgent(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete");
    }
  };

  if (showBuilder) {
    return (
      <div className="panel">
        <AgentBuilder
          onCreated={() => {
            setShowBuilder(false);
            void refresh();
          }}
          onCancel={() => setShowBuilder(false)}
        />
      </div>
    );
  }

  return (
    <div className="panel">
      <div className="panel-header">
        <h2>Agent Library</h2>
        <button className="btn btn-primary" onClick={() => setShowBuilder(true)}>
          + Create Agent
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {agents.length === 0 ? (
        <p className="empty-state">No agents created. Create one to get started.</p>
      ) : (
        <div className="card-list">
          {agents.map((agent: Agent) => (
            <div key={agent.id} className="card">
              <div className="card-header">
                <strong>{agent.name}</strong>
                <span className="badge">{agent.model}</span>
              </div>
              <div className="card-body">
                <p className="card-prompt">{agent.system_prompt.slice(0, 120)}...</p>
                {agent.capabilities.length > 0 && (
                  <div className="capability-pills">
                    {agent.capabilities.map((c: string) => (
                      <span key={c} className="pill">
                        {c}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <div className="card-actions">
                <button className="btn btn-sm" onClick={() => setTestAgent(agent)}>
                  Test
                </button>
                <button className="btn btn-sm btn-danger" onClick={() => handleDelete(agent.id)}>
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {testAgent && <TestAgentModal agent={testAgent} onClose={() => setTestAgent(null)} />}
    </div>
  );
}
