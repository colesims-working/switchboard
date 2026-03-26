/** Session store: tracks active session, endpoints, agents, and navigation state. */

import { create } from "zustand";
import type { Agent, Endpoint, Session, SessionStats, ViewName } from "../lib/types";

interface SessionStoreState {
  // Navigation
  currentView: ViewName;
  setView: (view: ViewName) => void;

  // Endpoints
  endpoints: Endpoint[];
  setEndpoints: (endpoints: Endpoint[]) => void;
  addEndpoint: (endpoint: Endpoint) => void;
  removeEndpoint: (id: string) => void;
  updateEndpoint: (endpoint: Endpoint) => void;

  // Agents
  agents: Agent[];
  setAgents: (agents: Agent[]) => void;
  addAgent: (agent: Agent) => void;
  removeAgent: (id: string) => void;
  updateAgent: (agent: Agent) => void;

  // Active session
  activeSession: Session | null;
  setActiveSession: (session: Session | null) => void;

  // Stats
  stats: SessionStats | null;
  setStats: (stats: SessionStats | null) => void;

  // UI flags
  isDemoMode: boolean;
  setDemoMode: (val: boolean) => void;
  showAddEndpoint: boolean;
  setShowAddEndpoint: (val: boolean) => void;
}

export const useSessionStore = create<SessionStoreState>((set) => ({
  currentView: "endpoints",
  setView: (view) => set({ currentView: view }),

  endpoints: [],
  setEndpoints: (endpoints) => set({ endpoints }),
  addEndpoint: (endpoint) => set((s) => ({ endpoints: [...s.endpoints, endpoint] })),
  removeEndpoint: (id) => set((s) => ({ endpoints: s.endpoints.filter((e) => e.id !== id) })),
  updateEndpoint: (endpoint) =>
    set((s) => ({ endpoints: s.endpoints.map((e) => (e.id === endpoint.id ? endpoint : e)) })),

  agents: [],
  setAgents: (agents) => set({ agents }),
  addAgent: (agent) => set((s) => ({ agents: [...s.agents, agent] })),
  removeAgent: (id) => set((s) => ({ agents: s.agents.filter((a) => a.id !== id) })),
  updateAgent: (agent) =>
    set((s) => ({ agents: s.agents.map((a) => (a.id === agent.id ? agent : a)) })),

  activeSession: null,
  setActiveSession: (session) =>
    set({ activeSession: session, currentView: session ? "sandbox" : "endpoints" }),

  stats: null,
  setStats: (stats) => set({ stats }),

  isDemoMode: false,
  setDemoMode: (val) => set({ isDemoMode: val }),
  showAddEndpoint: false,
  setShowAddEndpoint: (val) => set({ showAddEndpoint: val }),
}));
