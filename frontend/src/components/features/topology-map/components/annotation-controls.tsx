"use client";

import { Trash2 } from "lucide-react";

import { AlignButtons } from "@/components/shared/align/align-buttons";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

import { drawnSize } from "../hooks/use-annotation-nodes";
import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  type Annotation,
  type AnnotationSize,
} from "../types/annotations";
import { alignAnnotations } from "../utils/align";
import { LINES } from "../utils/colors";
import { flatten, lineEnds } from "../utils/line";
import { Choices, ColorSwatches } from "./style-controls";

const SIZES: { value: AnnotationSize; label: string }[] = [
  { value: "small", label: "Small" },
  { value: "medium", label: "Medium" },
  { value: "large", label: "Large" },
];
const ORIENTATIONS = [
  { value: "horizontal", label: "Horizontal" },
  { value: "vertical", label: "Vertical" },
] as const;

/** The value all share; `null` when they differ. */
const shared = <T,>(values: T[]): T | null =>
  values.every((value) => value === values[0]) ? (values[0] ?? null) : null;

/** `null` for a slanted line. */
function orientation(line: Annotation) {
  const [a, b] = lineEnds(line);
  if (a.y === b.y) return "horizontal";
  return a.x === b.x ? "vertical" : null;
}

/** Everything about the selected labels, lines and frames. */
export function AnnotationControls({ chosen }: { chosen: Annotation[] }) {
  const update = useTopologyMapStore((state) => state.updateAnnotations);
  const remove = useTopologyMapStore((state) => state.removeAnnotations);
  const move = useTopologyMapStore((state) => state.moveAnnotations);
  const ids = chosen.map((a) => a.id);
  const one = chosen.length === 1 ? chosen[0]! : null;
  const worded = chosen.filter((a) => a.kind !== "line");
  const lined = chosen.filter((a) => a.kind !== "label");

  return (
    <section className="space-y-3">
      {chosen.length > 1 ? (
        <AlignButtons
          onAlign={(alignment) =>
            move(alignAnnotations(chosen, alignment, drawnSize))
          }
        />
      ) : null}
      {one && one.kind !== "line" ? (
        <Input
          aria-label={one.kind === "label" ? "Text" : "Title"}
          maxLength={200}
          placeholder={one.kind === "label" ? "Text" : "Title (optional)"}
          value={one.text}
          onChange={(event) => update(ids, { text: event.target.value })}
        />
      ) : null}
      {worded.length === chosen.length ? (
        <Choices
          label="Text size"
          value={shared(worded.map((a) => a.size))}
          options={SIZES}
          onChange={(size) => update(ids, { size })}
        />
      ) : null}
      {lined.length === chosen.length ? (
        <Choices
          label="Line"
          value={shared(lined.map((a) => a.line as "solid" | "dashed"))}
          options={LINES as { value: "solid" | "dashed"; label: string }[]}
          onChange={(line) => update(ids, { line })}
        />
      ) : null}
      {one?.kind === "line" ? (
        <Choices
          label="Direction"
          value={orientation(one)}
          // A slanted line is neither, which is not "(mixed)".
          mixed={false}
          options={ORIENTATIONS}
          onChange={(value) =>
            update(ids, flatten(one, value === "vertical"))
          }
        />
      ) : null}
      <ColorSwatches
        label="Color"
        value={shared(chosen.map((a) => a.color))}
        onChange={(color) => update(ids, { color })}
      />
      <Button size="sm" variant="secondary" onClick={() => remove(ids)}>
        <Trash2 className="size-4" />
        Delete
      </Button>
    </section>
  );
}
