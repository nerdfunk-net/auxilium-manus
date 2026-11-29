"use client";

import { NodeResizer, type NodeProps } from "@xyflow/react";

import { cn } from "@/lib/utils";

import {
  fontStackFor,
  type LabelCanvasNode,
} from "../../types/workflow-canvas";
import { LABEL_LIMITS, normalizeLabelConfig } from "../../utils/label-config";

export function LabelNode({ data, selected }: NodeProps<LabelCanvasNode>) {
  const label = normalizeLabelConfig(data.pluginConfig);
  const { text, color, bold, font_size: fontSize } = label;
  const fontFamily = fontStackFor(label.font_family);

  return (
    <div
      className={cn(
        "relative flex h-full w-full items-center justify-center overflow-hidden rounded-md px-2",
        selected && "ring-2 ring-ring/40 ring-offset-1",
      )}
    >
      <NodeResizer
        isVisible={selected}
        minWidth={LABEL_LIMITS.width.min}
        minHeight={LABEL_LIMITS.height.min}
        maxWidth={LABEL_LIMITS.width.max}
        maxHeight={LABEL_LIMITS.height.max}
        lineClassName="!border-step"
        handleClassName="!h-2 !w-2 !rounded-sm !border-step-hover !bg-card"
      />
      <p
        className={cn(
          "w-full break-words text-center leading-snug",
          bold && "font-bold",
        )}
        style={{
          color,
          fontSize,
          fontFamily,
          fontWeight: bold ? 700 : 400,
        }}
      >
        {text || "Label"}
      </p>
    </div>
  );
}
