"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Boxes, LogOut, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";
import { usePersistedFlag } from "@/hooks/use-persisted-flag";
import { useResizableWidth, type ResizableWidthOptions } from "@/hooks/use-resizable-width";
import { useAuthStore } from "@/lib/auth-store";
import { writeUiCookie } from "@/lib/ui-cookie";
import { cn } from "@/lib/utils";

import { SidebarGroup } from "./sidebar-group";
import {
  IconTooltip,
  SIDEBAR_ITEM_CLASS,
  SIDEBAR_LAYOUT_CLASS,
  SidebarLabel,
  SidebarLink,
} from "./sidebar-item";
import { footerItems, navigationGroups } from "./sidebar-navigation";

const WIDTH: ResizableWidthOptions = {
  storageKey: "sidebar.width",
  defaultWidth: 224,
  minWidth: 200,
  maxWidth: 400,
  handleEdge: "right",
};

const NOTHING_SAVED: Record<string, string> = {};
const WIDTH_COOKIE = "sidebar.width";

interface AppSidebarProps {
  /** The sidebar.* cookies, read by the server layout. */
  savedState?: Record<string, string>;
}

export function AppSidebar({ savedState = NOTHING_SAVED }: AppSidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const user = useAuthStore((state) => state.user);
  const logout = useAuthStore((state) => state.logout);
  const queryClient = useQueryClient();
  const [isCollapsed, toggleCollapsed] = usePersistedFlag(
    "sidebar.collapsed",
    false,
    savedState["sidebar.collapsed"],
  );
  const { width, separatorProps, reset } = useResizableWidth({
    ...WIDTH,
    initialWidth: Number(savedState[WIDTH_COOKIE]) || undefined,
  });

  useEffect(() => writeUiCookie(WIDTH_COOKIE, String(width)), [width]);

  const handleSeparatorKey = useCallback(
    (event: KeyboardEvent<HTMLDivElement>) => {
      if (event.key === "Enter") reset();
      else separatorProps.onKeyDown(event);
    },
    [reset, separatorProps],
  );

  const groups = useMemo(
    () =>
      navigationGroups
        .map((group) => ({ ...group, items: group.items.filter((item) => item.canShow(user)) }))
        .filter((group) => group.items.length > 0),
    [user],
  );
  const visibleFooterItems = useMemo(
    () => footerItems.filter((item) => item.canShow(user)),
    [user],
  );

  const handleLogout = useCallback(async () => {
    await logout(queryClient);
    router.replace("/login");
    router.refresh();
  }, [logout, queryClient, router]);

  const footerLayout = isCollapsed ? "icon" : "tile";
  const toggleLabel = isCollapsed ? "Expand sidebar" : "Collapse sidebar";

  return (
    <aside
      className={cn("relative flex shrink-0 flex-col border-r bg-card", isCollapsed && "w-14")}
      style={isCollapsed ? undefined : { width }}
    >
      <div
        className={cn(
          "flex h-16 shrink-0 items-center gap-2 border-b px-3",
          isCollapsed && "justify-center",
        )}
      >
        {isCollapsed ? null : (
          <>
            <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground">
              <Boxes className="size-5" />
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">Auxilium Manus</p>
              <p className="truncate text-xs text-muted-foreground">NetDevOps builder</p>
            </div>
          </>
        )}
        <Button
          aria-label={toggleLabel}
          className="size-8 shrink-0"
          onClick={toggleCollapsed}
          size="icon"
          title={toggleLabel}
          type="button"
          variant="ghost"
        >
          {isCollapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
        </Button>
      </div>

      <nav className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-2">
        {groups.map((group) => (
          <SidebarGroup
            iconOnly={isCollapsed}
            items={group.items}
            key={group.label}
            label={group.label}
            pathname={pathname}
            savedOpen={savedState[group.storageKey]}
            storageKey={group.storageKey}
          />
        ))}
      </nav>

      <div className={cn("flex gap-1 border-t p-2", isCollapsed && "flex-col items-center")}>
        {visibleFooterItems.map((item) => (
          <SidebarLink item={item} key={item.label} layout={footerLayout} pathname={pathname} />
        ))}
        <IconTooltip label="Logout" layout={footerLayout}>
          <button
            className={cn(SIDEBAR_ITEM_CLASS, SIDEBAR_LAYOUT_CLASS[footerLayout])}
            onClick={handleLogout}
            title={isCollapsed ? undefined : "This signs you out everywhere."}
            type="button"
          >
            <LogOut className="size-4 shrink-0" />
            <SidebarLabel label="Logout" layout={footerLayout} />
          </button>
        </IconTooltip>
      </div>

      {isCollapsed ? null : (
        <div
          {...separatorProps}
          role="separator"
          aria-label="Resize sidebar"
          className="group absolute -right-1 top-0 z-20 flex h-full w-2 cursor-col-resize touch-none select-none justify-center focus-visible:outline-none"
          onDoubleClick={reset}
          onKeyDown={handleSeparatorKey}
          title="Drag to resize, double-click or Enter to reset"
        >
          <div className="h-full w-px group-hover:bg-primary group-focus-visible:bg-primary" />
        </div>
      )}
    </aside>
  );
}
