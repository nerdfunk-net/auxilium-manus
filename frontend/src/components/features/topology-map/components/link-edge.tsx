"use client";

import {
  BaseEdge,
  type Edge,
  EdgeLabelRenderer,
  type EdgeProps,
} from "@xyflow/react";

import type { MouseEvent } from "react";

import type { ResolvedLinkStyle } from "../types/styles";
import { DASHES, screenInk } from "../utils/colors";
import type { LinkShape } from "../utils/geometry";
import { labelSize } from "../utils/labels";

export type LinkEdgeType = Edge<
  LinkShape & {
    look: ResolvedLinkStyle;
    selected: boolean;
    onSelect: (event: MouseEvent) => void;
  },
  "link"
>;

type PortLabelProps = LinkShape["labels"][number] & {
  ink: string;
  selected: boolean;
  onSelect: (event: MouseEvent) => void;
};

function PortLabel({
  at,
  angle,
  text,
  ink,
  selected,
  onSelect,
}: PortLabelProps) {
  return (
    <button
      type="button"
      onClick={(event) => {
        // The label is a portal of the edge: without this React Flow handles the click a second time.
        event.stopPropagation();
        onSelect(event);
      }}
      className={`nopan pointer-events-auto absolute flex cursor-pointer items-center justify-center whitespace-pre text-center leading-4 rounded-lg border bg-card px-2 text-xs text-foreground ${
        selected ? "ring-2 ring-primary" : ""
      }`}
      style={{
        borderColor: ink,
        height: labelSize(text).height,
        transform: `translate(-50%, -50%) translate(${at.x}px, ${at.y}px) rotate(${angle}deg)`,
      }}
    >
      {text}
    </button>
  );
}

/** A link as `linkShapes` drew it, with its port names. */
export function LinkEdge({ id, data }: EdgeProps<LinkEdgeType>) {
  if (!data) return null;
  const ink = screenInk(data.look.color);

  return (
    <>
      {data.selected ? (
        <path
          d={data.path}
          fill="none"
          stroke="var(--color-primary)"
          strokeWidth={8}
          opacity={0.35}
        />
      ) : null}
      <BaseEdge
        id={id}
        path={data.path}
        style={{
          stroke: ink,
          strokeWidth: 2,
          strokeDasharray: DASHES[data.look.line],
        }}
      />
      <EdgeLabelRenderer>
        {data.labels.map((label, index) => (
          <PortLabel
            key={index}
            {...label}
            ink={ink}
            selected={data.selected}
            onSelect={data.onSelect}
          />
        ))}
      </EdgeLabelRenderer>
    </>
  );
}
