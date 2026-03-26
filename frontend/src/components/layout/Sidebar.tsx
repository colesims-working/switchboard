import type { ViewName } from "../../lib/types";
import { useSessionStore } from "../../stores/sessionStore";

const NAV_ITEMS: { view: ViewName; label: string; icon: string }[] = [
  { view: "endpoints", label: "Endpoints", icon: "🔌" },
  { view: "agents", label: "Agents", icon: "🤖" },
  { view: "sandbox", label: "Sandbox", icon: "⚡" },
];

export function Sidebar() {
  const { currentView, setView, activeSession } = useSessionStore();

  return (
    <nav className="sidebar">
      <div className="sidebar-header">
        <h1 className="sidebar-title">Switchboard</h1>
      </div>
      <ul className="sidebar-nav">
        {NAV_ITEMS.map(({ view, label, icon }) => (
          <li key={view}>
            <button
              className={`sidebar-item ${currentView === view ? "active" : ""}`}
              onClick={() => setView(view)}
            >
              <span className="sidebar-icon">{icon}</span>
              <span>{label}</span>
              {view === "sandbox" && activeSession && <span className="sidebar-badge">Live</span>}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
