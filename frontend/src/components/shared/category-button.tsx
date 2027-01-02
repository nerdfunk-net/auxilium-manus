"use client";

import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface CategoryButtonProps {
  label: string;
  tile: ReactNode;
  isSelected: boolean;
  onSelect: () => void;
  count?: number;
}

/** One entry of the category column of a library dialog. */
export function CategoryButton({
  label,
  tile,
  isSelected,
  onSelect,
  count,
}: CategoryButtonProps) {
  return (
    <button
      aria-current={isSelected ? "true" : undefined}
      className={cn(
        "flex w-full items-center gap-2.5 rounded-lg p-2 text-left text-[13px] transition-colors",
        isSelected ? "bg-accent font-semibold" : "hover:bg-accent/40",
      )}
      onClick={onSelect}
      type="button"
    >
      {tile}
      <span className="flex-1 truncate">{label}</span>
      {count === undefined ? null : (
        <span className="rounded-full bg-muted px-2 text-[11px] text-muted-foreground">
          {count}
        </span>
      )}
    </button>
  );
}
