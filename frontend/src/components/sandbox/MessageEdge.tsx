/** Custom React Flow edge with animated pulse. */

import { BaseEdge, getBezierPath, type EdgeProps } from "@xyflow/react";

export interface MessageEdgeData {
  status?: "success" | "warning" | "error";
  animated?: boolean;
  [key: string]: unknown;
}

const STATUS_COLORS: Record<string, string> = {
  success: "#22c55e",
  warning: "#eab308",
  error: "#ef4444",
};

export function MessageEdge(props: EdgeProps) {
  const { sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data } = props;
  const edgeData = data as MessageEdgeData | undefined;
  const status = edgeData?.status ?? "success";
  const color = STATUS_COLORS[status] ?? STATUS_COLORS.success;

  const [edgePath] = getBezierPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
  });

  return (
    <BaseEdge
      path={edgePath}
      style={{
        stroke: color,
        strokeWidth: 2,
        animation: edgeData?.animated ? "pulse 1.5s ease-in-out infinite" : undefined,
      }}
    />
  );
}
