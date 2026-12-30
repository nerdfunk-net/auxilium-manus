"use client";

import Link from "next/link";
import type { ReactElement } from "react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import type { NavigationItem } from "./sidebar-navigation";

export const SIDEBAR_ITEM_CLASS =
  "flex items-center rounded-lg text-sm text-muted-foreground transition-colors hover:bg-accent hover:text-accent-foreground";

/** "row": icon beside the label. "tile": label below the icon. "icon": label in a tooltip. */
export type SidebarItemLayout = "row" | "tile" | "icon";

export const SIDEBAR_LAYOUT_CLASS: Record<SidebarItemLayout, string> = {
  row: "gap-3 px-3 py-1.5",
  tile: "flex-1 flex-col gap-1 px-1 py-2 text-xs",
  icon: "size-9 justify-center",
};

export function SidebarLabel({ label, layout }: { label: string; layout: SidebarItemLayout }) {
  return <span className={layout === "icon" ? "sr-only" : "truncate"}>{label}</span>;
}

/** Shows the label as a tooltip beside an icon-only item. */
export function IconTooltip({
  children,
  label,
  layout,
}: {
  children: ReactElement;
  label: string;
  layout: SidebarItemLayout;
}) {
  if (layout !== "icon") return children;

  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

export function SidebarLink({
  item,
  layout,
  pathname,
}: {
  item: NavigationItem;
  layout: SidebarItemLayout;
  pathname: string;
}) {
  const isActive = item.isActive(pathname);

  return (
    <IconTooltip label={item.label} layout={layout}>
      <Link
        aria-current={isActive ? "page" : undefined}
        className={cn(
          SIDEBAR_ITEM_CLASS,
          SIDEBAR_LAYOUT_CLASS[layout],
          isActive && "bg-accent text-accent-foreground",
        )}
        href={item.href}
      >
        <item.icon className="size-4 shrink-0" />
        <SidebarLabel label={item.label} layout={layout} />
      </Link>
    </IconTooltip>
  );
}
