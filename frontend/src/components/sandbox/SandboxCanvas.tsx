/** React Flow canvas with agent nodes, message edges, auto-layout. */

import {
  ReactFlow,
  Background,
  Controls,
  type Node,
  type Edge,
  type NodeTypes,
  type EdgeTypes,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useCallback, useMemo, useState } from "react";
import type { SessionAgent } from "../../lib/types";
import { useCanvasStore } from "../../stores/canvasStore";
import { useMessageStore } from "../../stores/messageStore";
import { AgentNode, type AgentNodeData } from "./AgentNode";
import { DetailPanel } from "./DetailPanel";
import { ErrorOverlay } from "./ErrorOverlay";
import { MessageEdge } from "./MessageEdge";
import { PromptBar } from "./PromptBar";
import { StatsBar } from "./StatsBar";
import { ToastContainer } from "./Toast";

const nodeTypes: NodeTypes = { agent: AgentNode };
const edgeTypes: EdgeTypes = { message: MessageEdge };

interface Props {
  agents: SessionAgent[];
  placeholder?: string;
}

/** Simple force-directed layout: arrange agents in a circle. */
function layoutNodes(agents: SessionAgent[]): Node<AgentNodeData>[] {
  const cx = 400;
  const cy = 300;
  const radius = Math.max(150, agents.length * 60);

  return agents.map((a, i) => {
    const angle = (2 * Math.PI * i) / agents.length - Math.PI / 2;
    const x = a.position_x ?? cx + radius * Math.cos(angle);
    const y = a.position_y ?? cy + radius * Math.sin(angle);
    return {
      id: a.id,
      type: "agent",
      position: { x, y },
      data: {
        agentName: a.name,
        model: a.model,
        capabilities: a.capabilities,
      },
    };
  });
}

export function SandboxCanvas({ agents, placeholder }: Props) {
  const [selectedAgent, setSelectedAgent] = useState<SessionAgent | null>(null);
  const canvasNodes = useCanvasStore((s) => s.nodes);
  const { messages } = useMessageStore();

  const flowNodes = useMemo(() => layoutNodes(agents), [agents]);

  // Build edges from message pairs (agent → agent communication)
  const flowEdges = useMemo(() => {
    const edges: Edge[] = [];
    const seen = new Set<string>();

    for (const msg of messages) {
      if (msg.from_type === "agent" && msg.to_agent) {
        const fromAgent = agents.find((a) => a.name === msg.from_agent);
        const toAgent = agents.find((a) => a.name === msg.to_agent);
        if (fromAgent && toAgent) {
          const key = `${fromAgent.id}-${toAgent.id}`;
          if (!seen.has(key)) {
            seen.add(key);
            const agentState = canvasNodes[fromAgent.name]?.state;
            const status =
              agentState === "error" ? "error" : agentState === "thinking" ? "warning" : "success";
            edges.push({
              id: key,
              source: fromAgent.id,
              target: toAgent.id,
              type: "message",
              animated: agentState === "thinking" || agentState === "streaming",
              data: { status, animated: agentState === "thinking" || agentState === "streaming" },
            });
          }
        }
      }
    }
    return edges;
  }, [messages, agents, canvasNodes]);

  const handleNodeClick = useCallback(
    (_event: React.MouseEvent, node: Node) => {
      const agent = agents.find((a) => a.id === node.id);
      setSelectedAgent(agent ?? null);
    },
    [agents],
  );

  return (
    <div className="sandbox-canvas">
      <StatsBar />
      <div className="sandbox-canvas__flow">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          onNodeClick={handleNodeClick}
          fitView
          minZoom={0.3}
          maxZoom={2}
        >
          <Background />
          <Controls />
        </ReactFlow>
        <ErrorOverlay />
        <ToastContainer />
      </div>
      <PromptBar agents={agents} placeholder={placeholder} />
      {selectedAgent && (
        <DetailPanel selectedAgent={selectedAgent} onClose={() => setSelectedAgent(null)} />
      )}
    </div>
  );
}
