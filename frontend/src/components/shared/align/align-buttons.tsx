"use client";

import {
  AlignCenterHorizontal,
  AlignCenterVertical,
  AlignEndHorizontal,
  AlignEndVertical,
  AlignStartHorizontal,
  AlignStartVertical,
} from "lucide-react";

import { Button } from "@/components/ui/button";

import type { EdgeAlignment } from "./align-boxes";

const ACTIONS: {
  alignment: EdgeAlignment;
  label: string;
  shortLabel: string;
  icon: typeof AlignStartHorizontal;
}[] = [
  {
    alignment: "align-left",
    label: "Align left",
    shortLabel: "Left",
    icon: AlignStartVertical,
  },
  {
    alignment: "align-center-horizontal",
    label: "Center horizontally",
    shortLabel: "Center",
    icon: AlignCenterVertical,
  },
  {
    alignment: "align-right",
    label: "Align right",
    shortLabel: "Right",
    icon: AlignEndVertical,
  },
  {
    alignment: "align-top",
    label: "Align top",
    shortLabel: "Top",
    icon: AlignStartHorizontal,
  },
  {
    alignment: "align-center-vertical",
    label: "Center vertically",
    shortLabel: "Middle",
    icon: AlignCenterHorizontal,
  },
  {
    alignment: "align-bottom",
    label: "Align bottom",
    shortLabel: "Bottom",
    icon: AlignEndHorizontal,
  },
];

/** The "Align" block of a right panel. */
export function AlignButtons({
  onAlign,
}: {
  onAlign: (alignment: EdgeAlignment) => void;
}) {
  return (
    <div>
      <p className="text-[11px] font-semibold uppercase tracking-[.05em] text-muted-foreground">
        Align
      </p>
      <div className="mt-2.5 grid grid-cols-3 gap-1.5">
        {ACTIONS.map(({ alignment, label, shortLabel, icon: Icon }) => (
          <Button
            className="h-8 justify-start gap-1 px-1.5 text-[10px]"
            key={alignment}
            onClick={() => onAlign(alignment)}
            size="sm"
            title={label}
            type="button"
            variant="outline"
          >
            <Icon className="size-3 shrink-0" aria-hidden />
            <span className="truncate">{shortLabel}</span>
          </Button>
        ))}
      </div>
    </div>
  );
}
