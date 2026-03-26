import { useState } from "react";
import { agents as api } from "../../lib/api";
import type { Agent, AgentTestResult } from "../../lib/types";

interface Props {
  agent: Agent;
  onClose: () => void;
}

export function TestAgentModal({ agent, onClose }: Props) {
  const [prompt, setPrompt] = useState("");
  const [maxTokens, setMaxTokens] = useState<number | undefined>(undefined);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AgentTestResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleTest = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setResult(null);

    try {
      const res = await api.test(agent.id, prompt, maxTokens);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Test failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal modal-lg" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3>Test Agent: {agent.name}</h3>
          <button className="btn-close" onClick={onClose}>
            &times;
          </button>
        </div>

        <form onSubmit={handleTest}>
          <div className="form-group">
            <label htmlFor="test-prompt">Prompt</label>
            <textarea
              id="test-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              rows={3}
              placeholder="Enter a test prompt..."
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="test-max-tokens">Max Tokens (optional)</label>
            <input
              id="test-max-tokens"
              type="number"
              value={maxTokens ?? ""}
              onChange={(e) => setMaxTokens(e.target.value ? parseInt(e.target.value) : undefined)}
              placeholder={String(agent.max_tokens)}
              min={1}
              max={128000}
            />
          </div>

          <button type="submit" className="btn btn-primary" disabled={loading || !prompt}>
            {loading ? "Running..." : "Send Test"}
          </button>
        </form>

        {error && <div className="error-banner">{error}</div>}

        {result && (
          <div className="test-result">
            <div className="test-metrics">
              <span>Tokens in: {result.tokens_in}</span>
              <span>Tokens out: {result.tokens_out}</span>
              <span>Latency: {result.latency_ms}ms</span>
            </div>

            <div className="form-group">
              <label>Response</label>
              <pre className="test-response">{result.response}</pre>
            </div>

            <details>
              <summary>Effective System Prompt</summary>
              <pre className="test-prompt-preview">{result.effective_system_prompt}</pre>
            </details>
          </div>
        )}
      </div>
    </div>
  );
}
