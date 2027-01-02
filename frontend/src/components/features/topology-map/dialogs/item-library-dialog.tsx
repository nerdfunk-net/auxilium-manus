"use client";

import { LayoutGrid, type LucideIcon, Search } from "lucide-react";
import { useState } from "react";

import { CategoryButton } from "@/components/shared/category-button";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

import { type AnnotationKind, MAX_ANNOTATIONS } from "../types/annotations";
import {
  ITEM_CATEGORIES,
  type ItemCategory,
  LIBRARY_ITEMS,
  type LibraryItem,
} from "../utils/item-library";

interface ItemLibraryDialogProps {
  /** No further label, line or frame fits on the map. */
  full: boolean;
  onAdd: (kind: AnnotationKind) => void;
  onClose: () => void;
}

type CategoryKey = ItemCategory | "all";

const tile = (Icon: LucideIcon) => (
  <span className="flex size-[26px] shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
    <Icon className="size-3.5" aria-hidden />
  </span>
);

const matches = (item: LibraryItem, search: string) =>
  `${item.title} ${item.description}`
    .toLowerCase()
    .includes(search.trim().toLowerCase());

/** The library behind "Add new Item", built like the Steps library. Mounted while open. */
export function ItemLibraryDialog({
  full,
  onAdd,
  onClose,
}: ItemLibraryDialogProps) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<CategoryKey>("all");
  const [selectedKind, setSelectedKind] = useState<AnnotationKind | null>(null);

  const found = LIBRARY_ITEMS.filter((item) => matches(item, search));
  const items = found.filter(
    (item) => category === "all" || item.category === category,
  );
  const selected = items.find((item) => item.kind === selectedKind) ?? null;
  const add = (kind: AnnotationKind) => {
    if (!full) onAdd(kind);
  };

  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent
        className="flex h-[80vh] max-h-[720px] flex-col gap-0 p-0 sm:max-w-4xl"
        // The search input takes focus itself (autoFocus).
        onOpenAutoFocus={(event) => event.preventDefault()}
      >
        <div className="shrink-0 border-b px-5 py-3.5">
          <DialogTitle>Item library</DialogTitle>
          <DialogDescription className="text-xs">
            Pick a category, select an item and press Add.
          </DialogDescription>
        </div>
        <div className="grid min-h-0 flex-1 grid-cols-[220px_1fr]">
          <nav
            aria-label="Item categories"
            className="flex min-h-0 flex-col gap-0.5 overflow-y-auto border-r p-2"
          >
            <CategoryButton
              count={found.length}
              isSelected={category === "all"}
              label="All"
              onSelect={() => setCategory("all")}
              tile={tile(LayoutGrid)}
            />
            {ITEM_CATEGORIES.map(({ key, label, icon }) => (
              <CategoryButton
                count={found.filter((item) => item.category === key).length}
                isSelected={category === key}
                key={key}
                label={label}
                onSelect={() => setCategory(key)}
                tile={tile(icon)}
              />
            ))}
          </nav>
          <div className="flex min-h-0 flex-col">
            <div className="shrink-0 border-b p-3">
              <div className="flex items-center gap-2 rounded-[10px] border bg-muted/60 px-3 py-2">
                <Search
                  className="size-4 shrink-0 text-muted-foreground"
                  aria-hidden
                />
                <Input
                  aria-label="Search items"
                  autoFocus
                  className="h-auto border-none bg-transparent p-0 text-[13px] shadow-none focus-visible:ring-0"
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search items…"
                  value={search}
                />
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto p-3">
              {items.length === 0 ? (
                <p className="px-2 py-8 text-center text-[13px] text-muted-foreground">
                  {search.trim()
                    ? `No items match "${search}".`
                    : "Nothing here yet."}
                </p>
              ) : (
                <div className="grid grid-cols-[repeat(auto-fill,minmax(112px,1fr))] gap-2">
                  {items.map((item) => (
                    <ItemTile
                      key={item.kind}
                      isSelected={item.kind === selected?.kind}
                      item={item}
                      onSelect={() => setSelectedKind(item.kind)}
                      onActivate={() => add(item.kind)}
                    />
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
        <Description item={selected} full={full} onAdd={add} />
      </DialogContent>
    </Dialog>
  );
}

function ItemTile({
  isSelected,
  item,
  onSelect,
  onActivate,
}: {
  isSelected: boolean;
  item: LibraryItem;
  onSelect: () => void;
  onActivate: () => void;
}) {
  const Icon = item.icon;
  return (
    <button
      aria-pressed={isSelected}
      className={cn(
        "flex flex-col items-center gap-2 rounded-xl border bg-card p-3 text-center transition-colors",
        "hover:border-info-border hover:bg-info/60",
        isSelected && "border-ring bg-accent ring-2 ring-ring",
      )}
      onClick={onSelect}
      onDoubleClick={onActivate}
      type="button"
    >
      <span className="flex size-12 items-center justify-center rounded-xl bg-muted">
        <Icon className="size-6" aria-hidden />
      </span>
      <span className="text-[11.5px] font-medium leading-tight">
        {item.title}
      </span>
    </button>
  );
}

function Description({
  item,
  full,
  onAdd,
}: {
  item: LibraryItem | null;
  full: boolean;
  onAdd: (kind: AnnotationKind) => void;
}) {
  return (
    <div className="flex h-32 shrink-0 items-start gap-4 border-t bg-muted/30 p-4">
      <div className="min-w-0 flex-1">
        {item ? (
          <>
            <p className="text-sm font-semibold">{item.title}</p>
            <p className="mt-1 text-[12.5px] text-muted-foreground">
              {item.description}
            </p>
          </>
        ) : (
          <p className="text-[13px] text-muted-foreground">
            Select an item to see what it does.
          </p>
        )}
        {full ? (
          <p className="mt-1 text-[12px] text-destructive">
            A map holds at most {MAX_ANNOTATIONS} labels, lines and frames.
          </p>
        ) : null}
      </div>
      <Button
        className="self-end"
        disabled={!item || full}
        onClick={() => item && onAdd(item.kind)}
        type="button"
      >
        Add
      </Button>
    </div>
  );
}
