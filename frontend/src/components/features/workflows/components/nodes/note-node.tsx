"use client";

import { NodeResizer, type NodeProps } from "@xyflow/react";

import { cn } from "@/lib/utils";

import type { NoteCanvasNode } from "../../types/workflow-canvas";
import {
  NOTE_LIMITS,
  normalizeNoteConfig,
  noteFontStack,
} from "../../utils/note-config";
import { NoteMarkdown } from "./note-markdown";

/**
 * Canvas decoration "Add Note": a resizable sticky note whose text is Markdown. No handles — it
 * is never connected and never executed. While selected the note scrolls with the mouse wheel
 * (`nowheel`); otherwise the wheel zooms the canvas as everywhere else.
 */
export function NoteNode({ data, selected }: NodeProps<NoteCanvasNode>) {
  const note = normalizeNoteConfig(data.pluginConfig);
  const { text, color, font_size: fontSize } = note;
  const backgroundColor = note.background_color;
  const fontFamily = noteFontStack(note);

  return (
    <div
      className={cn(
        "relative h-full w-full rounded-md border border-black/10 shadow-sm",
        selected && "ring-2 ring-ring/40 ring-offset-1",
      )}
      style={{ backgroundColor }}
    >
      <NodeResizer
        isVisible={selected}
        minWidth={NOTE_LIMITS.width.min}
        minHeight={NOTE_LIMITS.height.min}
        maxWidth={NOTE_LIMITS.width.max}
        maxHeight={NOTE_LIMITS.height.max}
        lineClassName="!border-step"
        handleClassName="!h-2 !w-2 !rounded-sm !border-step-hover !bg-card"
      />
      <div
        className={cn(
          "h-full w-full px-3 py-2",
          selected ? "nowheel overflow-auto" : "overflow-hidden",
        )}
        data-testid="note-node-body"
      >
        {text.trim() ? (
          <NoteMarkdown
            markdown={text}
            style={{ color, fontSize, fontFamily }}
          />
        ) : (
          <p className="text-xs italic opacity-60" style={{ color }}>
            Empty note
          </p>
        )}
      </div>
    </div>
  );
}
