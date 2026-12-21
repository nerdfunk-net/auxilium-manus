"use client";

import { Check, ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";

import { WIDGET_CATEGORIES } from "@/components/features/dashboard/constants/widget-categories";
import type { WidgetDefinition, WidgetId } from "@/components/features/dashboard/types/dashboard";
import { cn } from "@/lib/utils";

interface WidgetTreeProps {
  widgets: readonly WidgetDefinition[];
  selectedId: WidgetId | null;
  activeWidgetIds: ReadonlySet<WidgetId>;
  instanceCounts: ReadonlyMap<WidgetId, number>;
  onSelect: (id: WidgetId) => void;
}

/** Cards grouped by category; a category folds away, a card is selected with a click. */
export function WidgetTree({ widgets, selectedId, activeWidgetIds, instanceCounts, onSelect }: WidgetTreeProps) {
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());

  const toggle = (category: string) =>
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      return next;
    });

  return (
    <div aria-label="Card categories" className="flex flex-col gap-1" role="tree">
      {WIDGET_CATEGORIES.map((category) => {
        const members = widgets.filter((widget) => widget.category === category.id);
        if (members.length === 0) return null;
        const isOpen = !collapsed.has(category.id);
        const Chevron = isOpen ? ChevronDown : ChevronRight;
        return (
          <div key={category.id} role="none">
            <button
              aria-expanded={isOpen}
              aria-selected={false}
              className="flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-left text-xs font-semibold uppercase tracking-wide text-muted-foreground hover:bg-muted"
              onClick={() => toggle(category.id)}
              role="treeitem"
              type="button"
            >
              <Chevron aria-hidden className="size-3.5" />
              <span className="flex-1">{category.label}</span>
              <span className="font-normal tabular-nums">{members.length}</span>
            </button>
            {isOpen ? (
              <div className="ml-3 flex flex-col gap-0.5 border-l pl-2" role="group">
                {members.map((widget) => {
                  const count = instanceCounts.get(widget.id) ?? 0;
                  const isActive = activeWidgetIds.has(widget.id);
                  const isSelected = widget.id === selectedId;
                  return (
                    <button
                      aria-selected={isSelected}
                      className={cn(
                        "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted",
                        isSelected && "bg-muted font-medium",
                        isActive && !widget.multiInstance && "text-muted-foreground",
                      )}
                      key={widget.id}
                      onClick={() => onSelect(widget.id)}
                      role="treeitem"
                      type="button"
                    >
                      <widget.icon aria-hidden className="size-4 shrink-0" />
                      <span className="flex-1 truncate">{widget.title}</span>
                      {widget.multiInstance ? (
                        count > 0 ? (
                          <span aria-label={`${count} on your dashboard`} className="text-xs tabular-nums">
                            ×{count}
                          </span>
                        ) : null
                      ) : isActive ? (
                        <Check aria-label="Already on your dashboard" className="size-3.5" />
                      ) : null}
                    </button>
                  );
                })}
              </div>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
