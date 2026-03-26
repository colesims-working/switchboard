import { useState } from "react";
import { agents as api } from "../../lib/api";
import type { Endpoint } from "../../lib/types";
import { useSessionStore } from "../../stores/sessionStore";
import { AGENT_TEMPLATES, type TemplateConfig } from "./AgentTemplates";

interface Props {
  onCreated: () => void;
  onCancel: () => void;
}

export function AgentBuilder({ onCreated, onCancel }: Props) {
  const { endpoints } = useSessionStore();

  const [name, setName] = useState("");
  const [endpointId, setEndpointId] = useState(endpoints[0]?.id ?? "");
  const [model, setModel] = useState("gpt-4o");
  const [systemPrompt, setSystemPrompt] = useState(
    "You are a helpful assistant. Your job is to...",
  );
  const [template, setTemplate] = useState<string | null>(null);

  // Advanced
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [tools, setTools] = useState<string[]>([]);
  const [temperature, setTemperature] = useState(0.7);
  const [maxTokens, setMaxTokens] = useState(4096);
  const [capabilities, setCapabilities] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const selectedEndpoint = endpoints.find((e: Endpoint) => e.id === endpointId);
  const availableModels = selectedEndpoint?.models ?? [];

  const applyTemplate = (tmpl: TemplateConfig) => {
    setTemplate(tmpl.id);
    setSystemPrompt(tmpl.system_prompt);
    setTools(tmpl.tools);
    setTemperature(tmpl.temperature);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);

    try {
      await api.create({
        name,
        endpoint_id: endpointId,
        model,
        system_prompt: systemPrompt,
        tools,
        temperature,
        max_tokens: maxTokens,
        capabilities: capabilities
          .split(",")
          .map((c) => c.trim())
          .filter(Boolean),
        template: template ?? undefined,
      });
      onCreated();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create agent");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form className="agent-builder" onSubmit={handleSubmit}>
      <h3>Create Agent</h3>

      {/* Templates */}
      <div className="template-row">
        {AGENT_TEMPLATES.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`template-btn ${template === t.id ? "selected" : ""}`}
            onClick={() => applyTemplate(t)}
          >
            {t.name}
          </button>
        ))}
      </div>

      {/* Required fields */}
      <div className="form-group">
        <label htmlFor="agent-name">Name *</label>
        <input
          id="agent-name"
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="My Agent"
          required
        />
      </div>

      <div className="form-row">
        <div className="form-group">
          <label htmlFor="agent-endpoint">Endpoint + Model *</label>
          <select
            id="agent-endpoint"
            value={endpointId}
            onChange={(e) => setEndpointId(e.target.value)}
            required
          >
            <option value="">Select endpoint...</option>
            {endpoints.map((ep: Endpoint) => (
              <option key={ep.id} value={ep.id}>
                {ep.name}
              </option>
            ))}
          </select>
        </div>
        <div className="form-group">
          <label htmlFor="agent-model">Model *</label>
          {availableModels.length > 0 ? (
            <select id="agent-model" value={model} onChange={(e) => setModel(e.target.value)}>
              {availableModels.map((m: string) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          ) : (
            <input
              id="agent-model"
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="gpt-4o"
              required
            />
          )}
        </div>
      </div>

      <div className="form-group">
        <label htmlFor="agent-prompt">System Prompt *</label>
        <textarea
          id="agent-prompt"
          value={systemPrompt}
          onChange={(e) => setSystemPrompt(e.target.value)}
          rows={4}
          required
        />
      </div>

      {/* Advanced toggle */}
      <button type="button" className="btn btn-sm" onClick={() => setShowAdvanced(!showAdvanced)}>
        {showAdvanced ? "Hide Advanced" : "Show Advanced"}
      </button>

      {showAdvanced && (
        <div className="advanced-section">
          <div className="form-group">
            <label htmlFor="agent-caps">Capability Tags (comma-separated)</label>
            <input
              id="agent-caps"
              type="text"
              value={capabilities}
              onChange={(e) => setCapabilities(e.target.value)}
              placeholder="research, analysis"
            />
          </div>

          <div className="form-group">
            <label>Tools</label>
            <div className="checkbox-group">
              {["discover_agents", "call_agent"].map((tool) => (
                <label key={tool} className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={tools.includes(tool)}
                    onChange={(e) => {
                      if (e.target.checked) setTools([...tools, tool]);
                      else setTools(tools.filter((t) => t !== tool));
                    }}
                  />
                  {tool}
                </label>
              ))}
            </div>
          </div>

          <div className="form-row">
            <div className="form-group">
              <label htmlFor="agent-temp">Temperature ({temperature})</label>
              <input
                id="agent-temp"
                type="range"
                min="0"
                max="2"
                step="0.1"
                value={temperature}
                onChange={(e) => setTemperature(parseFloat(e.target.value))}
              />
            </div>
            <div className="form-group">
              <label htmlFor="agent-max-tok">Max Tokens</label>
              <input
                id="agent-max-tok"
                type="number"
                value={maxTokens}
                onChange={(e) => setMaxTokens(parseInt(e.target.value) || 4096)}
                min={1}
                max={128000}
              />
            </div>
          </div>
        </div>
      )}

      {error && <div className="error-banner">{error}</div>}

      <div className="form-actions">
        <button type="button" className="btn btn-secondary" onClick={onCancel}>
          Cancel
        </button>
        <button
          type="submit"
          className="btn btn-primary"
          disabled={loading || !name || !endpointId || !model}
        >
          {loading ? "Creating..." : "Create Agent"}
        </button>
      </div>
    </form>
  );
}
