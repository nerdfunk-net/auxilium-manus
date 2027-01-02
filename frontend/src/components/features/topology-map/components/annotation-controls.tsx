"use client";

import { Frame, Minus, Trash2, Type } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  type Annotation,
  type AnnotationSize,
  MAX_ANNOTATIONS,
} from "../types/annotations";
import { isVertical } from "../utils/annotations";
import { LINES } from "../utils/colors";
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
const KINDS = [
  { kind: "label", label: "Add label", icon: Type },
  { kind: "line", label: "Add line", icon: Minus },
  { kind: "box", label: "Add frame", icon: Frame },
] as const;

/** New labels, lines and frames; they appear in the middle of what is in view. */
export function AddAnnotations() {
  const add = useTopologyMapStore((state) => state.addAnnotation);
  const full = useTopologyMapStore(
    (state) => state.annotations.length >= MAX_ANNOTATIONS,
  );
  return (
    <div className="flex flex-wrap gap-1">
      {KINDS.map(({ kind, label, icon: Icon }) => (
        <Button
          key={kind}
          disabled={full}
          onClick={() => add(kind)}
          size="sm"
          variant="outline"
        >
          <Icon className="size-4" />
          {label}
        </Button>
      ))}
    </div>
  );
}

/** The value all share; `null` when they differ. */
const shared = <T,>(values: T[]): T | null =>
  values.every((value) => value === values[0]) ? (values[0] ?? null) : null;

/** Everything about the selected labels, lines and frames. */
export function AnnotationControls({ chosen }: { chosen: Annotation[] }) {
  const update = useTopologyMapStore((state) => state.updateAnnotations);
  const remove = useTopologyMapStore((state) => state.removeAnnotations);
  const ids = chosen.map((a) => a.id);
  const one = chosen.length === 1 ? chosen[0]! : null;
  const worded = chosen.filter((a) => a.kind !== "line");
  const lined = chosen.filter((a) => a.kind !== "label");

  return (
    <section className="space-y-3">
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
          value={isVertical(one) ? "vertical" : "horizontal"}
          options={ORIENTATIONS}
          onChange={(value) => {
            if ((value === "vertical") !== isVertical(one)) {
              update(ids, { width: one.height, height: one.width });
            }
          }}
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
