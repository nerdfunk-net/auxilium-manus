"use client";

import { useState } from "react";

import { WidgetPreview } from "@/components/features/dashboard/components/widget-preview";
import { WidgetTree } from "@/components/features/dashboard/components/widget-tree";
import { WIDGET_CATEGORIES } from "@/components/features/dashboard/constants/widget-categories";
import { WIDGET_REGISTRY } from "@/components/features/dashboard/registry/widget-registry";
import type { WidgetDefinition, WidgetId } from "@/components/features/dashboard/types/dashboard";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

interface AddWidgetDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  activeWidgetIds: Set<WidgetId>;
  onAdd: (id: WidgetId) => void;
}

const ALL_WIDGETS: readonly WidgetDefinition[] = Object.values(WIDGET_REGISTRY);

function firstAvailable(activeWidgetIds: ReadonlySet<WidgetId>): WidgetId | null {
  for (const category of WIDGET_CATEGORIES) {
    const match = ALL_WIDGETS.find(
      (widget) => widget.category === category.id && !activeWidgetIds.has(widget.id),
    );
    if (match) return match.id;
  }
  return ALL_WIDGETS[0]?.id ?? null;
}

interface AddWidgetPanelProps {
  activeWidgetIds: ReadonlySet<WidgetId>;
  onAdd: (id: WidgetId) => void;
}

// Mounted only while the dialog is open, so the selection starts fresh every time.
function AddWidgetPanel({ activeWidgetIds, onAdd }: AddWidgetPanelProps) {
  const [selectedId, setSelectedId] = useState<WidgetId | null>(() => firstAvailable(activeWidgetIds));
  const selected = selectedId ? WIDGET_REGISTRY[selectedId] : null;
  const categoryLabel = WIDGET_CATEGORIES.find((c) => c.id === selected?.category)?.label;
  const isActive = selected ? activeWidgetIds.has(selected.id) : false;

  return (
    <div className="grid min-h-0 flex-1 grid-cols-[16rem_1fr] border-t">
      <nav className="min-h-0 overflow-y-auto border-r p-3">
        <WidgetTree
          activeWidgetIds={activeWidgetIds}
          onSelect={setSelectedId}
          selectedId={selectedId}
          widgets={ALL_WIDGETS}
        />
      </nav>
      <section aria-live="polite" className="flex min-h-0 flex-col items-center gap-4 overflow-y-auto bg-muted/30 p-6">
        {selected ? (
          <>
            <WidgetPreview id={selected.id} />
            <div className="max-w-sm text-center">
              <p className="text-xs uppercase tracking-wide text-muted-foreground">{categoryLabel}</p>
              <h3 className="mt-0.5 text-lg font-semibold">{selected.title}</h3>
              <p className="mt-1 text-sm text-muted-foreground">{selected.description}</p>
            </div>
            <Button disabled={isActive} onClick={() => onAdd(selected.id)} type="button">
              {isActive ? "Already on your dashboard" : "Add card"}
            </Button>
          </>
        ) : null}
      </section>
    </div>
  );
}

export function AddWidgetDialog({
  open,
  onOpenChange,
  activeWidgetIds,
  onAdd,
}: AddWidgetDialogProps) {
  return (
    <Dialog onOpenChange={onOpenChange} open={open}>
      <DialogContent className="flex h-[32rem] max-h-[90vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl">
        <DialogHeader className="p-6 pb-4">
          <DialogTitle>Add card</DialogTitle>
          <DialogDescription>
            Pick a card from the list to see what it looks like, then add it to your dashboard.
          </DialogDescription>
        </DialogHeader>
        <AddWidgetPanel
          activeWidgetIds={activeWidgetIds}
          onAdd={(id) => {
            onAdd(id);
            onOpenChange(false);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}
