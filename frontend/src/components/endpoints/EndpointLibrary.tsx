import { useCallback, useEffect, useState } from "react";
import { endpoints as api } from "../../lib/api";
import type { Endpoint } from "../../lib/types";
import { useSessionStore } from "../../stores/sessionStore";
import { AddEndpointModal } from "./AddEndpointModal";

export function EndpointLibrary() {
  const { endpoints, setEndpoints, removeEndpoint, showAddEndpoint, setShowAddEndpoint } =
    useSessionStore();
  // Consume the global "show add" flag as initial state
  const [showAdd, setShowAdd] = useState(() => {
    if (showAddEndpoint) {
      setShowAddEndpoint(false);
      return true;
    }
    return false;
  });
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const list = await api.list();
      setEndpoints(list);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load endpoints");
    }
  }, [setEndpoints]);

  useEffect(() => {
    let cancelled = false;
    api
      .list()
      .then((list) => {
        if (!cancelled) setEndpoints(list);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [setEndpoints]);

  const handleDelete = async (id: string) => {
    try {
      await api.delete(id);
      removeEndpoint(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to delete");
    }
  };

  const handleTest = async (id: string) => {
    try {
      const result = await api.test(id);
      alert(`Connection OK! Found ${result.models.length} models.`);
      void refresh();
    } catch (e) {
      alert(`Test failed: ${e instanceof Error ? e.message : "Unknown error"}`);
    }
  };

  return (
    <div className="panel">
      <div className="panel-header">
        <h2>Endpoint Library</h2>
        <button className="btn btn-primary" onClick={() => setShowAdd(true)}>
          + Add Endpoint
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {endpoints.length === 0 ? (
        <p className="empty-state">No endpoints configured. Add one to get started.</p>
      ) : (
        <div className="card-list">
          {endpoints.map((ep: Endpoint) => (
            <div key={ep.id} className="card">
              <div className="card-header">
                <strong>{ep.name}</strong>
                <span className="badge">{ep.provider}</span>
              </div>
              <div className="card-body">
                <span className="muted">Key: {ep.api_key_preview}</span>
                {ep.models.length > 0 && <span className="muted">{ep.models.length} models</span>}
              </div>
              <div className="card-actions">
                <button className="btn btn-sm" onClick={() => handleTest(ep.id)}>
                  Test
                </button>
                <button className="btn btn-sm btn-danger" onClick={() => handleDelete(ep.id)}>
                  Delete
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {showAdd && (
        <AddEndpointModal
          onClose={() => setShowAdd(false)}
          onCreated={() => {
            setShowAdd(false);
            void refresh();
          }}
        />
      )}
    </div>
  );
}
