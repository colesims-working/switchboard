import { useState } from "react";
import { endpoints as api } from "../../lib/api";

const PROVIDERS = [
  { id: "openai", name: "OpenAI", available: true },
  { id: "anthropic", name: "Anthropic", available: false },
  { id: "google", name: "Google AI", available: false },
  { id: "mistral", name: "Mistral", available: false },
  { id: "cohere", name: "Cohere", available: false },
  { id: "local", name: "Local / Custom", available: false },
];

interface Props {
  onClose: () => void;
  onCreated: () => void;
}

export function AddEndpointModal({ onClose, onCreated }: Props) {
  const [provider, setProvider] = useState("openai");
  const [name, setName] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tested, setTested] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);

    try {
      const ep = await api.create({
        name: name || `${provider} endpoint`,
        provider,
        api_key: apiKey,
        base_url: baseUrl || undefined,
      });

      // Auto-test after creation
      try {
        await api.test(ep.id);
        setTested(true);
      } catch {
        // Test failed but endpoint was created
      }

      onCreated();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create endpoint");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <h3>Add Endpoint</h3>
          <button className="btn-close" onClick={onClose}>
            &times;
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          {/* Provider grid */}
          <div className="provider-grid">
            {PROVIDERS.map((p) => (
              <button
                key={p.id}
                type="button"
                className={`provider-card ${provider === p.id ? "selected" : ""} ${!p.available ? "disabled" : ""}`}
                onClick={() => p.available && setProvider(p.id)}
                disabled={!p.available}
              >
                <span className="provider-name">{p.name}</span>
                {!p.available && <span className="coming-soon">Coming soon</span>}
              </button>
            ))}
          </div>

          <div className="form-group">
            <label htmlFor="ep-name">Name</label>
            <input
              id="ep-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="My OpenAI Endpoint"
            />
          </div>

          <div className="form-group">
            <label htmlFor="ep-key">API Key</label>
            <input
              id="ep-key"
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="sk-..."
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="ep-url">Base URL (optional)</label>
            <input
              id="ep-url"
              type="url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://api.openai.com/v1"
            />
          </div>

          {error && <div className="error-banner">{error}</div>}
          {tested && <div className="success-banner">Connection tested successfully!</div>}

          <div className="modal-actions">
            <button type="button" className="btn btn-secondary" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={loading || !apiKey}>
              {loading ? "Saving..." : "Save & Test"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
