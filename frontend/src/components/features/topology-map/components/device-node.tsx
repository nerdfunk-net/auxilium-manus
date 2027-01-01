"use client";

import { Handle, type Node, type NodeProps, Position } from "@xyflow/react";
import { Plus } from "lucide-react";
import type { MouseEvent } from "react";

import type { MapColor } from "../types/styles";
import { PALETTE } from "../utils/colors";
import { NODE_HEIGHT, NODE_WIDTH } from "../utils/geometry";

/** Adding a neighbour from its box; `blocked` says why that is not possible now. */
export interface NodeAdd {
  run: () => void;
  blocked: string | null;
}

export type DeviceNodeType = Node<
  {
    name: string;
    added: boolean;
    marked: boolean;
    color: MapColor;
    add: NodeAdd | null;
  },
  "device"
>;

const BOX = { width: NODE_WIDTH, height: NODE_HEIGHT };
// React Flow draws an edge only between handles; the line itself starts at the box border.
const HIDDEN = "!pointer-events-none !opacity-0";

function AddButton({ name, add }: { name: string; add: NodeAdd }) {
  const handleClick = (event: MouseEvent) => {
    // The node under the button would take the click as a selection.
    event.stopPropagation();
    if (!add.blocked) add.run();
  };
  return (
    <button
      type="button"
      aria-label={`Add ${name}`}
      // Not `disabled`: a disabled button shows no tooltip and lets the click through.
      aria-disabled={add.blocked !== null}
      title={add.blocked ?? `Add ${name}`}
      onClick={handleClick}
      className="nodrag nopan absolute -top-2.5 -right-2.5 flex h-5 w-5 items-center justify-center rounded-full border bg-card text-foreground shadow-sm hover:bg-accent aria-disabled:cursor-not-allowed aria-disabled:text-muted-foreground/50"
    >
      <Plus className="h-3.5 w-3.5" />
    </button>
  );
}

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
      className={`relative flex items-center justify-center rounded-md border bg-card px-2 text-sm shadow-sm ${border} ${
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
      {data.add ? <AddButton name={data.name} add={data.add} /> : null}
      <Handle
        type="source"
        position={Position.Right}
        className={HIDDEN}
        isConnectable={false}
      />
    </div>
  );
}
