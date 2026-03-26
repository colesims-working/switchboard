/** Per-node error badge with tooltip, rendered as an overlay on the canvas. */

import { useCanvasStore } from "../../stores/canvasStore";

export function ErrorOverlay() {
  const nodes = useCanvasStore((s) => s.nodes);
  const errorNodes = Object.values(nodes).filter((n) => n.state === "error");

  if (errorNodes.length === 0) return null;

  return (
    <div className="error-overlay">
      {errorNodes.map((n) => (
        <div
          key={n.id}
          className="error-overlay__badge"
          title={`${n.agentName} encountered an error`}
        >
          {n.agentName}: Error
        </div>
      ))}
    </div>
  );
}
