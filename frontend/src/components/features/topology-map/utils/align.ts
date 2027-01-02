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

interface Items {
  annotations: Annotation[];
  /** The places of the devices, and the keys of the ones to align. */
  positions: Positions;
  keys: string[];
}

/** Keep annotation ids and device keys apart: a device may be named like anything. */
const NOTE = "note:";
const DEVICE = "device:";

/**
 * The new places of devices and annotations, aligned with each other:
 * devices by their map key, annotations by id.
 */
export function alignItems(
  { annotations, positions, keys }: Items,
  alignment: EdgeAlignment,
  drawnSize: (id: string) => Size | null,
): { devices: Positions; annotations: Positions } {
  const noteBoxes = annotations.map((a) => visibleBox(a, drawnSize));
  const deviceBoxes = keys.flatMap((id) =>
    positions[id]
      ? [{ id, ...positions[id], width: NODE_WIDTH, height: NODE_HEIGHT }]
      : [],
  );
  const aligned = alignBoxes(
    [
      ...deviceBoxes.map((box) => ({ ...box, id: DEVICE + box.id })),
      ...noteBoxes.map((box) => ({ ...box, id: NOTE + box.id })),
    ],
    alignment,
  );
  return {
    devices: Object.fromEntries(
      deviceBoxes.map(({ id }) => [id, aligned.get(DEVICE + id)!]),
    ),
    // By how far the visible box moved: a line's `x` and `y` are not its corner.
    annotations: Object.fromEntries(
      annotations.map((annotation, index) => {
        const from = noteBoxes[index]!;
        const to = aligned.get(NOTE + annotation.id)!;
        return [
          annotation.id,
          {
            x: annotation.x + to.x - from.x,
            y: annotation.y + to.y - from.y,
          },
        ];
      }),
    ),
  };
}
