/** Canvas store: agent node states and stream previews. Strictly decoupled from message store. */

import { create } from "zustand";
import type { AgentNodeState, CanvasNode } from "../lib/types";

interface CanvasStoreState {
  nodes: Record<string, CanvasNode>;

  setNodes: (nodes: Record<string, CanvasNode>) => void;

  updateNodeState: (agentName: string, state: AgentNodeState) => void;

  updateStreamPreview: (agentName: string, delta: string) => void;

  clearStreamPreview: (agentName: string) => void;

  initNode: (node: CanvasNode) => void;

  removeNode: (agentName: string) => void;

  resetAll: () => void;
}

export const useCanvasStore = create<CanvasStoreState>((set) => ({
  nodes: {},

  setNodes: (nodes) => set({ nodes }),

  updateNodeState: (agentName, state) =>
    set((s) => {
      const node = s.nodes[agentName];
      if (!node) return s;
      return { nodes: { ...s.nodes, [agentName]: { ...node, state } } };
    }),

  updateStreamPreview: (agentName, delta) =>
    set((s) => {
      const node = s.nodes[agentName];
      if (!node) return s;
      // Keep max ~200 chars for preview (3 lines approx)
      const preview = (node.streamPreview + delta).slice(-200);
      return { nodes: { ...s.nodes, [agentName]: { ...node, streamPreview: preview } } };
    }),

  clearStreamPreview: (agentName) =>
    set((s) => {
      const node = s.nodes[agentName];
      if (!node) return s;
      return { nodes: { ...s.nodes, [agentName]: { ...node, streamPreview: "" } } };
    }),

  initNode: (node) =>
    set((s) => ({
      nodes: { ...s.nodes, [node.agentName]: node },
    })),

  removeNode: (agentName) =>
    set((s) => {
      const rest = Object.fromEntries(Object.entries(s.nodes).filter(([k]) => k !== agentName));
      return { nodes: rest };
    }),

  resetAll: () => set({ nodes: {} }),
}));
