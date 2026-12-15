import { describe, expect, it } from "vitest";

import type {
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "../types/workflow-canvas";
import {
  sanitizeCanvasEdge,
  sanitizeCanvasNode,
} from "./canvas-allow-list";
import { canvasPersistPayload } from "./canvas-persist-payload";
import { migrateCanvasState } from "./migrate-canvas";

const EVIL = { dangerouslySetInnerHTML: { __html: "<img src=x onerror=alert(1)>" } };

function evilNode(extra: Record<string, unknown> = {}): PersistedCanvasNode {
  return {
    id: "n1",
    type: "workflowNode",
    position: { x: 1, y: 2 },
    zIndex: 1,
    data: { kind: "custom-step", overview: "ov" },
    domAttributes: EVIL,
    className: "x",
    style: { width: 10, height: 20, backgroundImage: "url(http://evil/x.png)" },
    ...extra,
  } as unknown as PersistedCanvasNode;
}

function evilEdge(): WorkflowCanvasEdge {
  return {
    id: "e1",
    source: "n1",
    target: "n2",
    type: "waypoint",
    data: { edgeStyle: "bezier" },
    domAttributes: EVIL,
    style: { stroke: "red" },
  } as unknown as WorkflowCanvasEdge;
}

describe("canvas allow-list", () => {
  it("drops domAttributes, className and unsafe style from a node", () => {
    const out = sanitizeCanvasNode(evilNode()) as unknown as Record<string, unknown>;
    expect(out.domAttributes).toBeUndefined();
    expect(out.className).toBeUndefined();
    expect(out.style).toEqual({ width: 10, height: 20 });
    expect(out.position).toEqual({ x: 1, y: 2 });
  });

  it("drops style entirely when it has no numeric size", () => {
    const out = sanitizeCanvasNode(
      evilNode({ style: { background: "url(x)" } }),
    ) as unknown as Record<string, unknown>;
    expect("style" in out).toBe(false);
  });

  it("drops domAttributes and style from an edge", () => {
    const out = sanitizeCanvasEdge(evilEdge()) as unknown as Record<string, unknown>;
    expect(out.domAttributes).toBeUndefined();
    expect(out.style).toBeUndefined();
    expect(out.data).toEqual({ edgeStyle: "bezier" });
  });

  it("returns a clean node and edge unchanged (same object)", () => {
    const node = evilNode({ domAttributes: undefined, className: undefined, style: { width: 1, height: 2 } });
    delete (node as unknown as Record<string, unknown>).domAttributes;
    delete (node as unknown as Record<string, unknown>).className;
    expect(sanitizeCanvasNode(node)).toBe(node);
    const edge = sanitizeCanvasEdge(evilEdge());
    expect(sanitizeCanvasEdge(edge)).toBe(edge);
  });

  it("strips on load and flags the canvas as migrated", () => {
    const result = migrateCanvasState([evilNode()], [evilEdge()], []);
    expect(result.migrated).toBe(true);
    expect("domAttributes" in result.nodes[0]).toBe(false);
    expect("domAttributes" in result.edges[0]).toBe(false);
  });

  it("strips on save so an edit cannot write the fields back", () => {
    const payload = canvasPersistPayload([evilNode()], [evilEdge()], [], []);
    expect("domAttributes" in payload.canvas_nodes[0]).toBe(false);
    expect("className" in payload.canvas_nodes[0]).toBe(false);
    expect("domAttributes" in payload.canvas_edges[0]).toBe(false);
    expect("style" in payload.canvas_edges[0]).toBe(false);
  });
});
