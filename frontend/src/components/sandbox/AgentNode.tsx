/** Custom React Flow node: agent card with state machine indicators. */

import { Handle, Position, type NodeProps } from "@xyflow/react";
import { useCanvasStore } from "../../stores/canvasStore";

export interface AgentNodeData {
  agentName: string;
  model: string;
  capabilities: string[];
  [key: string]: unknown;
}

const STATE_STYLES: Record<string, { border: string; opacity: number; label: string }> = {
  idle: { border: "#555", opacity: 0.7, label: "" },
  thinking: { border: "#3b82f6", opacity: 1, label: "Thinking..." },
  streaming: { border: "#22c55e", opacity: 1, label: "" },
  tool_executing: { border: "#eab308", opacity: 1, label: "Running tool..." },
  error: { border: "#ef4444", opacity: 1, label: "Error" },
};

export function AgentNode({ data }: NodeProps) {
  const nodeData = data as AgentNodeData;
  const canvasNode = useCanvasStore((s) => s.nodes[nodeData.agentName]);
  const state = canvasNode?.state ?? "idle";
  const streamPreview = canvasNode?.streamPreview ?? "";
  const style = STATE_STYLES[state] ?? STATE_STYLES.idle;

  return (
    <div
      className={`agent-node agent-node--${state}`}
      style={{ borderColor: style.border, opacity: style.opacity }}
    >
      <Handle type="target" position={Position.Left} />

      <div className="agent-node__header">
        <span className="agent-node__name">{nodeData.agentName}</span>
        <span className="agent-node__model">{nodeData.model}</span>
      </div>

      {nodeData.capabilities.length > 0 && (
        <div className="agent-node__caps">
          {nodeData.capabilities.map((c: string) => (
            <span key={c} className="pill">
              {c}
            </span>
          ))}
        </div>
      )}

      {/* State indicator */}
      {state === "thinking" && <div className="agent-node__thinking">Thinking...</div>}
      {state === "tool_executing" && <div className="agent-node__tool">Running tool...</div>}
      {state === "error" && (
        <div className="agent-node__error" title="Click for details">
          Error
        </div>
      )}

      {/* Stream preview: max 3 lines with ellipsis */}
      {streamPreview && <div className="agent-node__stream">{streamPreview.slice(-150)}</div>}

      <Handle type="source" position={Position.Right} />
    </div>
  );
}
