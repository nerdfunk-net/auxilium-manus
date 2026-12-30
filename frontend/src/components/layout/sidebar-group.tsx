"use client";

import { Triangle } from "lucide-react";

import { usePersistedFlag } from "@/hooks/use-persisted-flag";
import { cn } from "@/lib/utils";

import { SidebarLink } from "./sidebar-item";
import type { NavigationItem } from "./sidebar-navigation";

interface SidebarGroupProps {
  label: string;
  storageKey: string;
  items: NavigationItem[];
  pathname: string;
  /** Icon strip: no header, and every item shows whether or not the group is open. */
  iconOnly: boolean;
  savedOpen?: string;
}

export function SidebarGroup({
  label,
  storageKey,
  items,
  pathname,
  iconOnly,
  savedOpen,
}: SidebarGroupProps) {
  const [isOpen, toggle] = usePersistedFlag(storageKey, true, savedOpen);
  // A closed group still shows the current page, so the sidebar always says where you are.
  const shownItems =
    iconOnly || isOpen ? items : items.filter((item) => item.isActive(pathname));

  return (
    <div
      aria-label={label}
      className={cn(
        "flex flex-col gap-0.5",
        iconOnly && "items-center border-t pt-2 first:border-t-0 first:pt-0",
      )}
      role="group"
    >
      {iconOnly ? null : (
        <button
          aria-expanded={isOpen}
          className="flex items-center justify-between rounded-lg px-3 py-1 text-xs font-semibold uppercase tracking-wider text-accent-foreground hover:bg-accent"
          onClick={toggle}
          type="button"
        >
          {label}
          <Triangle
            aria-hidden
            className={cn("size-2 fill-current", isOpen ? "rotate-180" : "rotate-90")}
          />
        </button>
      )}
      {shownItems.map((item) => (
        <SidebarLink
          item={item}
          key={item.label}
          layout={iconOnly ? "icon" : "row"}
          pathname={pathname}
        />
      ))}
    </div>
  );
}
