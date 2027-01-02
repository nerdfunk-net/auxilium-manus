"use client";

import {
  type Node,
  NodeResizeControl,
  type NodeProps,
  type ResizeParams,
} from "@xyflow/react";

import type { Annotation } from "../types/annotations";
import {
  FONT_SIZE,
  isVertical,
  LINE_THICKNESS,
  MIN_LENGTH,
} from "../utils/annotations";
import { screenInk } from "../utils/colors";

export type AnnotationNodeType = Node<
  {
    annotation: Annotation;
    onResize: (params: ResizeParams) => void;
  },
  "annotation"
>;

const HANDLE = "size-2.5! rounded-sm! border-primary! bg-background!";

function Handles({ annotation, onResize }: AnnotationNodeType["data"]) {
  const positions =
    annotation.kind === "box"
      ? (["top-left", "top-right", "bottom-left", "bottom-right"] as const)
      : isVertical(annotation)
        ? (["top", "bottom"] as const)
        : (["left", "right"] as const);
  return positions.map((position) => (
    <NodeResizeControl
      key={position}
      position={position}
      className={HANDLE}
      style={{ pointerEvents: "all" }}
      minWidth={
        annotation.kind === "line" && isVertical(annotation)
          ? LINE_THICKNESS
          : MIN_LENGTH
      }
      minHeight={
        annotation.kind === "line" && !isVertical(annotation)
          ? LINE_THICKNESS
          : MIN_LENGTH
      }
      onResizeEnd={(_event, params) => onResize(params)}
    />
  ));
}

// The inside of a frame lets clicks through to what lies in it; its border can be grabbed.
const EDGES = [
  "inset-x-0 -top-1 h-2",
  "inset-x-0 -bottom-1 h-2",
  "inset-y-0 -left-1 w-2",
  "inset-y-0 -right-1 w-2",
];

export function AnnotationNode({
  data,
  selected,
}: NodeProps<AnnotationNodeType>) {
  const { annotation } = data;
  const { kind, text, size, color, line } = annotation;
  const ink = screenInk(color);
  const font = { color: ink, fontSize: FONT_SIZE[size] };

  if (kind === "label") {
    return (
      <div
        className={`rounded-sm px-0.5 font-semibold whitespace-pre ${selected ? "ring-2 ring-primary" : ""}`}
        style={font}
      >
        {text || <span className="opacity-40">(empty label)</span>}
      </div>
    );
  }

  if (kind === "box") {
    return (
      <>
        <div
          className={`relative size-full rounded-lg border-2 ${selected ? "ring-2 ring-primary" : ""}`}
          style={{ borderColor: ink, borderStyle: line }}
        >
          {EDGES.map((edge) => (
            <div
              key={edge}
              className={`absolute cursor-move ${edge}`}
              style={{ pointerEvents: "all" }}
            />
          ))}
          {text ? (
            <span
              className="absolute top-1 left-2 cursor-move font-semibold whitespace-pre"
              style={{ ...font, pointerEvents: "all" }}
            >
              {text}
            </span>
          ) : null}
        </div>
        {selected ? <Handles {...data} /> : null}
      </>
    );
  }

  const vertical = isVertical(annotation);
  return (
    <>
      <div
        className={`flex size-full items-center justify-center ${selected ? "bg-primary/10" : ""}`}
      >
        <div
          className={vertical ? "h-full border-l-2" : "w-full border-t-2"}
          style={{ borderColor: ink, borderStyle: line }}
        />
      </div>
      {selected ? <Handles {...data} /> : null}
    </>
  );
}
