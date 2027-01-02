"use client";

import { Plus } from "lucide-react";
import type { DragEvent } from "react";

import { Button } from "@/components/ui/button";

interface AddItemButtonProps {
  label: string;
  /** Marks the drag, so that only the canvas that belongs to it takes the drop. */
  mimeType: string;
  onClick: () => void;
  /** Icon-only variant for a collapsed panel. */
  compact?: boolean;
}

/**
 * Opens a library, by a click or by dragging it onto the canvas.
 * The drag source is a wrapper <div>, because Firefox does not reliably start
 * a drag from a <button>.
 */
export function AddItemButton({
  label,
  mimeType,
  onClick,
  compact = false,
}: AddItemButtonProps) {
  const handleDragStart = (event: DragEvent<HTMLDivElement>) => {
    event.dataTransfer.setData(mimeType, "add");
    event.dataTransfer.effectAllowed = "copy";
  };

  return (
    <div className="cursor-grab" draggable onDragStart={handleDragStart} role="presentation">
      {compact ? (
        <Button aria-label={label} onClick={onClick} size="icon" title={label} type="button">
          <Plus className="size-4" aria-hidden />
        </Button>
      ) : (
        <Button onClick={onClick} type="button">
          <Plus className="size-4" aria-hidden />
          {label}
        </Button>
      )}
    </div>
  );
}
