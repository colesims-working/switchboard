import { AgentLibrary } from "./components/agents/AgentLibrary";
import { EndpointLibrary } from "./components/endpoints/EndpointLibrary";
import { Sidebar } from "./components/layout/Sidebar";
import { WelcomeScreen } from "./components/layout/WelcomeScreen";
import { SandboxErrorBoundary } from "./components/sandbox/ErrorBoundary";
import { SandboxView } from "./components/sandbox/SandboxView";
import { useSessionStore } from "./stores/sessionStore";

function MainContent() {
  const { currentView, endpoints, showAddEndpoint } = useSessionStore();

  // Show welcome screen if no endpoints and user hasn't clicked "Add Endpoint"
  if (currentView === "endpoints" && endpoints.length === 0 && !showAddEndpoint) {
    return <WelcomeScreen />;
  }

  switch (currentView) {
    case "endpoints":
      return <EndpointLibrary />;
    case "agents":
      return <AgentLibrary />;
    case "sandbox":
      return (
        <SandboxErrorBoundary>
          <SandboxView />
        </SandboxErrorBoundary>
      );
  }
}

export default function App() {
  return (
    <div className="app">
      <Sidebar />
      <main className="main-content">
        <MainContent />
      </main>
    </div>
  );
}
