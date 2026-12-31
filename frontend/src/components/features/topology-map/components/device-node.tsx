"use client";

import { Handle, type Node, type NodeProps, Position } from "@xyflow/react";

import type { MapColor } from "../types/styles";
import { PALETTE } from "../utils/colors";
import { NODE_HEIGHT, NODE_WIDTH } from "../utils/geometry";

export type DeviceNodeType = Node<
  { name: string; added: boolean; marked: boolean; color: MapColor },
  "device"
>;

const BOX = { width: NODE_WIDTH, height: NODE_HEIGHT };
// React Flow draws an edge only between handles; the line itself starts at the box border.
const HIDDEN = "!pointer-events-none !opacity-0";

export function DeviceNode({ data }: NodeProps<DeviceNodeType>) {
  const colored = data.color !== "default";
  const { ink, fill } = PALETTE[data.color];
  // The default follows the theme; its `!` classes would beat the inline color of the others.
  const border = colored
    ? ""
    : data.added
      ? "border-foreground/70!"
      : "border-muted-foreground!";
  // On a pale fill the text stays dark in either theme.
  const style = colored
    ? {
        ...BOX,
        backgroundColor: fill,
        borderColor: ink,
        color: PALETTE.default.ink,
      }
    : BOX;
  return (
    <div
      style={style}
      data-marked={data.marked || undefined}
      className={`flex items-center justify-center rounded-md border bg-card px-2 text-sm shadow-sm ${border} ${
        data.added ? "font-medium" : "border-dashed text-muted-foreground"
      } ${data.marked ? "ring-2 ring-primary" : ""}`}
      title={data.added ? data.name : `${data.name} (not added)`}
    >
      <Handle
        type="target"
        position={Position.Left}
        className={HIDDEN}
        isConnectable={false}
      />
      <span className="truncate">{data.name}</span>
      <Handle
        type="source"
        position={Position.Right}
        className={HIDDEN}
        isConnectable={false}
      />
    </div>
  );
}
