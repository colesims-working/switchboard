import { useSessionStore } from "../../stores/sessionStore";

export function WelcomeScreen() {
  const { setView, setDemoMode, setShowAddEndpoint } = useSessionStore();

  return (
    <div className="welcome">
      <div className="welcome-content">
        <h2 className="welcome-title">Welcome to Switchboard</h2>
        <p className="welcome-subtitle">
          A visual sandbox for building and orchestrating AI agents.
          <br />
          Bring an API key. Everything else just works.
        </p>
        <div className="welcome-actions">
          <button
            className="btn btn-primary"
            onClick={() => {
              setShowAddEndpoint(true);
            }}
          >
            Add an Endpoint
          </button>
          <button
            className="btn btn-secondary"
            onClick={() => {
              setDemoMode(true);
              setView("sandbox");
            }}
          >
            Try Demo Mode
          </button>
        </div>
      </div>
    </div>
  );
}
