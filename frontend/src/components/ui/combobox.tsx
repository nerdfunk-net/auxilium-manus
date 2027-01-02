"use client";

import * as Popover from "@radix-ui/react-popover";
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export interface ComboboxOption {
  value: string;
  label: string;
}

interface ComboboxProps {
  options: ComboboxOption[];
  value: string;
  onValueChange: (value: string) => void;
  placeholder?: string;
  searchPlaceholder?: string;
  emptyText?: string;
  disabled?: boolean;
  className?: string;
  /** Id of the trigger button, so a `<Label htmlFor>` can point at it. */
  id?: string;
  /** Name of the trigger button where no visible label exists. */
  "aria-label"?: string;
  /** Render the list in normal flow instead of an absolutely positioned
   * popover — use inside scroll/overflow containers (e.g. dialogs) that
   * would otherwise clip it. */
  inline?: boolean;
  /** Render the list in a layer over the page: it covers what is below and no
   * scroll container (e.g. of a dialog) cuts it off. */
  portal?: boolean;
}

/**
 * Dependency-free searchable select. Filters `options` client-side as the
 * user types; does not fetch data itself. Mirrors the trigger styling of
 * `Select`/`SelectTrigger` and the popover/dismissal pattern already used in
 * run-input-device-list-field.tsx, without pulling in cmdk/Popover.
 */
export function Combobox({
  options,
  value,
  onValueChange,
  placeholder = "Select value...",
  searchPlaceholder = "Search...",
  emptyText = "No results.",
  disabled = false,
  className,
  id,
  "aria-label": ariaLabel,
  inline = false,
  portal = false,
}: ComboboxProps) {
  const [open, setOpen] = useState(false);
  const [searchTerm, setSearchTerm] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const selectedOption = useMemo(
    () => options.find((option) => option.value === value),
    [options, value],
  );

  const filteredOptions = useMemo(() => {
    const query = searchTerm.trim().toLowerCase();
    if (!query) {
      return options;
    }
    return options.filter((option) =>
      option.label.toLowerCase().includes(query),
    );
  }, [options, searchTerm]);

  const closeCombobox = () => {
    setOpen(false);
    setSearchTerm("");
  };

  useEffect(() => {
    // The popover of a portal closes itself; its list is not inside the container.
    if (!open || portal) {
      return undefined;
    }

    const handleClickOutside = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        closeCombobox();
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [open, portal]);

  useEffect(() => {
    if (open) {
      searchInputRef.current?.focus();
    }
  }, [open]);

  const handleToggle = () => {
    if (open) {
      closeCombobox();
    } else {
      setOpen(true);
    }
  };

  const handleSelect = (option: ComboboxOption) => {
    onValueChange(option.value);
    closeCombobox();
  };

  const handleKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === "Escape") {
      closeCombobox();
    }
  };

  const trigger = (
    <Button
      aria-label={ariaLabel}
      className={cn(
        "w-full justify-between font-normal",
        !selectedOption && "text-muted-foreground",
        className,
      )}
      disabled={disabled}
      id={id}
      // The popover's trigger toggles by itself.
      onClick={portal ? undefined : handleToggle}
      onKeyDown={handleKeyDown}
      type="button"
      variant="outline"
    >
      <span className="truncate">
        {selectedOption ? selectedOption.label : placeholder}
      </span>
      <ChevronDown className="size-4 shrink-0 opacity-50" />
    </Button>
  );
  const list = (
    <>
      <div className="border-b border-border p-1.5">
        <Input
          className="h-8"
          onChange={(event) => setSearchTerm(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={searchPlaceholder}
          ref={searchInputRef}
          value={searchTerm}
        />
      </div>
      <div className="max-h-64 overflow-auto p-1">
        {filteredOptions.length > 0 ? (
          filteredOptions.map((option) => (
            <Button
              className="h-auto w-full justify-start gap-2 rounded-sm px-2 py-1.5 text-left text-sm font-normal"
              key={option.value}
              onClick={() => handleSelect(option)}
              type="button"
              variant="ghost"
            >
              <Check
                className={cn(
                  "size-4 shrink-0",
                  option.value === value ? "opacity-100" : "opacity-0",
                )}
              />
              <span className="truncate">{option.label}</span>
            </Button>
          ))
        ) : (
          <p className="px-2 py-1.5 text-sm text-muted-foreground">
            {emptyText}
          </p>
        )}
      </div>
    </>
  );
  const panel =
    "overflow-hidden rounded-md border border-border bg-popover shadow-lg";

  if (portal) {
    return (
      // Modal: inside a dialog the list must take the focus and the mouse wheel.
      <Popover.Root
        modal
        open={open}
        onOpenChange={(next) => (next ? setOpen(true) : closeCombobox())}
      >
        <Popover.Trigger asChild>{trigger}</Popover.Trigger>
        <Popover.Portal>
          <Popover.Content
            align="start"
            sideOffset={4}
            className={cn(
              panel,
              // Above a dialog, which is z-50 itself.
              "z-[60] w-(--radix-popover-trigger-width) min-w-56",
            )}
          >
            {list}
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    );
  }

  return (
    <div className="relative" ref={containerRef}>
      {trigger}

      {open ? (
        <div className={cn(panel, "mt-1 w-full", !inline && "absolute z-50")}>
          {list}
        </div>
      ) : null}
    </div>
  );
}
