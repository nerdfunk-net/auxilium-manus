"use client";

import { useNodesState } from "@xyflow/react";
import { useEffect, useMemo } from "react";

import type { AnnotationNodeType } from "../components/annotation-node";
import { useTopologyMapStore } from "../stores/topology-map-store";

/** Keeps their ids apart from the device names. */
export const NOTE_PREFIX = "note:";

/** The size an annotation has on screen, in map units (zoom does not change it). */
export function drawnSize(id: string) {
  const node = document.querySelector<HTMLElement>(
    `.react-flow__node[data-id="${CSS.escape(NOTE_PREFIX + id)}"]`,
  );
  return node?.offsetWidth
    ? { width: node.offsetWidth, height: node.offsetHeight }
    : null;
}

/** The labels, lines and frames of the map as React Flow nodes. */
export function useAnnotationNodes() {
  const annotations = useTopologyMapStore((state) => state.annotations);
  // The whole selection: after a click React Flow may have unmarked an item that stays selected.
  const selection = useTopologyMapStore((state) => state.selection);
  const update = useTopologyMapStore((state) => state.updateAnnotations);
  const [nodes, setNodes, onNodesChange] = useNodesState<AnnotationNodeType>(
    [],
  );

  useEffect(() => {
    setNodes((previous) => {
      const known = new Map(previous.map((node) => [node.id, node]));
      return annotations.map((annotation) => {
        const id = NOTE_PREFIX + annotation.id;
        const { kind, x, y, width, height } = annotation;
        const sized = kind === "label" ? {} : { width, height };
        return {
          ...known.get(id),
          id,
          type: "annotation" as const,
          position: { x, y },
          ...sized,
          selected: selection.annotations?.includes(annotation.id) ?? false,
          // Behind the devices and links; a label stays readable on top.
          zIndex: kind === "label" ? 1 : -1,
          // A frame and a line take the pointer only where they are drawn.
          style: kind === "label" ? {} : { pointerEvents: "none" as const },
          data: {
            annotation,
            onReshape: (box) => update([annotation.id], box),
            onResize: (box) =>
              update([annotation.id], {
                x: box.x,
                y: box.y,
                width: box.width,
                height: box.height,
              }),
          },
        };
      });
    });
  }, [annotations, selection, setNodes, update]);

  return useMemo(() => ({ nodes, onNodesChange }), [nodes, onNodesChange]);
}
