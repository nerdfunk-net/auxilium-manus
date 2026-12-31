import {
  BarChart3,
  CalendarClock,
  FileCode,
  FolderGit2,
  GitPullRequestArrow,
  LayoutDashboard,
  MessageCircleQuestion,
  Network,
  Waypoints,
  PlayCircle,
  Settings,
  Share2,
  UserRound,
  Workflow,
} from "lucide-react";

import type { AuthUser } from "@/lib/auth";
import { hasPermission } from "@/lib/permissions";

export type NavigationItem = {
  label: string;
  icon: typeof Workflow;
  href: string;
  isActive: (pathname: string) => boolean;
  canShow: (user: AuthUser | null) => boolean;
};

const workspaceItems: NavigationItem[] = [
  {
    label: "Dashboard",
    icon: LayoutDashboard,
    href: "/dashboard",
    isActive: (pathname) => pathname === "/dashboard",
    canShow: () => true,
  },
  {
    label: "Workflows",
    icon: Workflow,
    href: "/workflows",
    isActive: (pathname) => pathname === "/workflows",
    canShow: (user) => hasPermission(user, "workflows", "read"),
  },
  {
    label: "Inventory",
    icon: Network,
    href: "/inventory",
    isActive: (pathname) => pathname === "/inventory",
    canShow: (user) => hasPermission(user, "sources.nautobot", "read"),
  },
  {
    label: "Templates",
    icon: FileCode,
    href: "/templates",
    isActive: (pathname) => pathname.startsWith("/templates"),
    canShow: (user) => hasPermission(user, "templates", "read"),
  },
  {
    label: "Schedules",
    icon: CalendarClock,
    href: "/schedules",
    isActive: (pathname) => pathname === "/schedules",
    canShow: (user) =>
      hasPermission(user, "workflows", "execute") || hasPermission(user, "reports", "read"),
  },
  {
    label: "Runs",
    icon: PlayCircle,
    href: "/workflows/runs",
    isActive: (pathname) => pathname === "/workflows/runs",
    canShow: (user) => hasPermission(user, "workflow_runs", "read"),
  },
];

const toolItems: NavigationItem[] = [
  {
    label: "Ask the Net",
    icon: MessageCircleQuestion,
    href: "/ask-the-net",
    isActive: (pathname) => pathname.startsWith("/ask-the-net"),
    // The assistant only. What it can read depends on the user's other permissions: every tool
    // group (Batfish, Nautobot, runs, reports, ...) checks its own on each call in the backend.
    canShow: (user) => hasPermission(user, "ai_assistant", "use"),
  },
  {
    label: "Reports",
    icon: BarChart3,
    href: "/reports",
    isActive: (pathname) => pathname.startsWith("/reports"),
    canShow: (user) => hasPermission(user, "reports", "read"),
  },
  {
    label: "Git Files",
    icon: FolderGit2,
    href: "/git-files",
    isActive: (pathname) => pathname.startsWith("/git-files"),
    canShow: (user) => hasPermission(user, "git.files", "read"),
  },
  {
    label: "Config Map",
    icon: Waypoints,
    href: "/config-map",
    isActive: (pathname) => pathname.startsWith("/config-map"),
    canShow: (user) =>
      hasPermission(user, "git.files", "read") && hasPermission(user, "sources.nautobot", "read"),
  },
  {
    label: "Topology Map",
    icon: Share2,
    href: "/topology-map",
    isActive: (pathname) => pathname.startsWith("/topology-map"),
    canShow: (user) => hasPermission(user, "sources.nautobot", "read"),
  },
  {
    label: "Change Requests",
    icon: GitPullRequestArrow,
    href: "/change-requests",
    isActive: (pathname) => pathname.startsWith("/change-requests"),
    canShow: (user) => hasPermission(user, "change_requests", "read"),
  },
];

export const navigationGroups = [
  { label: "Workspace", storageKey: "sidebar.workspace.open", items: workspaceItems },
  { label: "Tools", storageKey: "sidebar.tools.open", items: toolItems },
];

export const footerItems: NavigationItem[] = [
  {
    label: "Settings",
    icon: Settings,
    href: "/settings/general",
    isActive: (pathname) => pathname.startsWith("/settings"),
    canShow: (user) =>
      hasPermission(user, "settings", "read") ||
      hasPermission(user, "general_settings", "write") ||
      hasPermission(user, "credentials", "read") ||
      hasPermission(user, "users", "read") ||
      hasPermission(user, "hatchet_settings", "read") ||
      hasPermission(user, "cache_settings", "read") ||
      hasPermission(user, "logging_settings", "read"),
  },
  {
    label: "Profile",
    icon: UserRound,
    href: "/profile",
    isActive: (pathname) => pathname === "/profile",
    canShow: () => true,
  },
];
