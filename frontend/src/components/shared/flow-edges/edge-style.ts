/**
 * Edge path style, shared by the React Flow canvases. Names match React Flow's built-in edge
 * types (https://reactflow.dev/examples/edges/edge-types) except "straight", which is a
 * polyline (the workflow canvas lets the user bend it) and not React Flow's plain line.
 */
export type EdgeStyle = "straight" | "bezier" | "step" | "smoothstep" | "smart";

/** The styles to choose from; "smart" says what it routes around. */
export function edgeStyleOptions(avoids: string): { value: EdgeStyle; label: string }[] {
  return [
    { value: "straight", label: "Straight" },
    { value: "bezier", label: "Bezier" },
    { value: "step", label: "Step" },
    { value: "smoothstep", label: "Smoothstep" },
    { value: "smart", label: `Smart (avoids ${avoids})` },
  ];
}
