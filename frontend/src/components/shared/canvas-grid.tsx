"use client";

import { Background, BackgroundVariant } from "@xyflow/react";
import { Grid3x3, type LucideIcon, Magnet } from "lucide-react";

import { cn } from "@/lib/utils";

const GRID_GAP = 22;
/** Equal to the dots' gap, so that a snapped position lands exactly on a dot. */
export const SNAP_GRID: [number, number] = [GRID_GAP, GRID_GAP];

/** The alignment dots of a React Flow canvas. */
export function AlignmentGrid() {
  return (
    <Background
      color="#94a3b8"
      gap={GRID_GAP}
      size={2}
      variant={BackgroundVariant.Dots}
    />
  );
}

interface ToggleProps {
  label: string;
  title: string;
  icon: LucideIcon;
  pressed: boolean;
  onChange: (pressed: boolean) => void;
}

function Toggle({ label, title, icon: Icon, pressed, onChange }: ToggleProps) {
  return (
    <button
      aria-label={label}
      aria-pressed={pressed}
      className={cn(
        "flex items-center justify-center rounded-[7px] border p-1.5 transition-colors",
        pressed
          ? "border-ring bg-muted text-foreground"
          : "text-muted-foreground hover:text-foreground",
      )}
      onClick={() => onChange(!pressed)}
      title={title}
      type="button"
    >
      <Icon className="size-3.5" aria-hidden />
    </button>
  );
}

interface GridTogglesProps {
  showGrid: boolean;
  onShowGridChange: (showGrid: boolean) => void;
  snapToGrid: boolean;
  onSnapToGridChange: (snapToGrid: boolean) => void;
}

/** The two switches of a canvas status bar: show the grid, snap to it. */
export function GridToggles(props: GridTogglesProps) {
  return (
    <>
      <Toggle
        label="Show grid"
        title="Show the alignment grid"
        icon={Grid3x3}
        pressed={props.showGrid}
        onChange={props.onShowGridChange}
      />
      <Toggle
        label="Snap to grid"
        title="Snap to the grid while dragging"
        icon={Magnet}
        pressed={props.snapToGrid}
        onChange={props.onSnapToGridChange}
      />
    </>
  );
}
