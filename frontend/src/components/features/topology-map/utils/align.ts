/** Which boxes on the map are aligned, and where they end up. */
import {
  type AlignBox,
  alignBoxes,
  type EdgeAlignment,
} from "@/components/shared/align/align-boxes";

import type { Annotation } from "../types/annotations";
import type { Positions } from "../types/topology-map";
import { extent } from "./annotations";
import { NODE_HEIGHT, NODE_WIDTH } from "./geometry";
import { lineEnds } from "./line";

type Size = { width: number; height: number };

/** What is seen of an annotation: a line has no width of its own. */
function visibleBox(
  annotation: Annotation,
  drawnSize: (id: string) => Size | null,
): AlignBox {
  const { id, kind } = annotation;
  if (kind === "line") {
    const [a, b] = lineEnds(annotation);
    return {
      id,
      x: Math.min(a.x, b.x),
      y: Math.min(a.y, b.y),
      width: Math.abs(b.x - a.x),
      height: Math.abs(b.y - a.y),
    };
  }
  const box = extent(annotation);
  // Only the browser knows how wide a label is.
  return { id, ...box, ...(kind === "label" ? drawnSize(id) : null) };
}

/** The new `x` and `y` of every annotation, by id. */
export function alignAnnotations(
  chosen: Annotation[],
  alignment: EdgeAlignment,
  drawnSize: (id: string) => Size | null,
): Positions {
  const boxes = chosen.map((a) => visibleBox(a, drawnSize));
  const aligned = alignBoxes(boxes, alignment);
  return Object.fromEntries(
    chosen.map((annotation, index) => {
      const from = boxes[index]!;
      const to = aligned.get(annotation.id)!;
      return [
        annotation.id,
        {
          x: annotation.x + to.x - from.x,
          y: annotation.y + to.y - from.y,
        },
      ];
    }),
  );
}

/** The new places of the devices `keys`, which all have one size. */
export function alignDevices(
  positions: Positions,
  keys: string[],
  alignment: EdgeAlignment,
): Positions {
  const boxes = keys.flatMap((id) =>
    positions[id]
      ? [{ id, ...positions[id], width: NODE_WIDTH, height: NODE_HEIGHT }]
      : [],
  );
  return Object.fromEntries(alignBoxes(boxes, alignment));
}
