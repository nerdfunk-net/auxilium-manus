import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AuthUser } from "@/lib/auth";

import { AppSidebar } from "./app-sidebar";

let user: Partial<AuthUser> | null = null;

vi.mock("next/navigation", () => ({
  usePathname: () => "/ask-the-net",
  useRouter: () => ({ replace: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("@tanstack/react-query", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-query")>()),
  useQueryClient: () => ({ clear: vi.fn() }),
}));
const logout = vi.fn();
vi.mock("@/lib/auth-store", () => ({
  useAuthStore: (selector: (state: unknown) => unknown) => selector({ user, logout }),
}));

function withPermissions(...permissions: string[]) {
  user = { username: "tester", permissions, roles: [] };
}

afterEach(() => {
  cleanup();
  user = null;
  logout.mockClear();
  window.localStorage.clear();
  document.cookie.split("; ").forEach((c) => {
    document.cookie = `${c.split("=")[0]}=; path=/; max-age=0`;
  });
});

const savedCookies = () =>
  Object.fromEntries(document.cookie.split("; ").filter(Boolean).map((c) => c.split("=")));

describe("AppSidebar: Ask the Net", () => {
  it.each([
    [["ai_assistant:use"]],
    [["ai_assistant:use", "sources.batfish:query"]],
    [["ai_assistant:use", "sources.nautobot:read", "reports:read"]],
  ])(
    "lists Ask the Net for a user who may use the assistant: %j",
    (permissions) => {
      withPermissions(...permissions);
      render(<AppSidebar />);

      const link = screen.getByRole("link", { name: "Ask the Net" });
      expect(link.getAttribute("href")).toBe("/ask-the-net");
      expect(link.getAttribute("aria-current")).toBe("page");
    },
  );

  it.each([
    [["sources.batfish:query"]],
    [["sources.nautobot:read", "reports:read"]],
    [["sources.batfish:read", "workflows:read"]],
    [[]],
  ])(
    "hides it without ai_assistant:use, whatever else the user holds: %j",
    (permissions) => {
      withPermissions(...permissions);
      render(<AppSidebar />);

      expect(screen.queryByRole("link", { name: "Ask the Net" })).toBeNull();
    },
  );
});

const EVERYTHING = [
  "workflows:read",
  "sources.nautobot:read",
  "templates:read",
  "reports:read",
  "workflow_runs:read",
  "ai_assistant:use",
  "git.files:read",
  "change_requests:read",
  "settings:read",
];

const linkNames = (name: string) =>
  within(screen.getByRole("group", { name }))
    .getAllByRole("link")
    .map((link) => link.textContent);

describe("AppSidebar: groups", () => {
  it("lists the items of both groups in order", () => {
    withPermissions(...EVERYTHING);
    render(<AppSidebar />);

    expect(linkNames("Workspace")).toEqual([
      "Dashboard",
      "Workflows",
      "Inventory",
      "Templates",
      "Schedules",
      "Runs",
    ]);
    expect(linkNames("Tools")).toEqual([
      "Ask the Net",
      "Reports",
      "Git Files",
      "Config Map",
      "Topology Map",
      "Change Requests",
    ]);
  });

  it("hides a group without a visible item", () => {
    withPermissions();
    render(<AppSidebar />);

    expect(screen.queryByRole("button", { name: "Tools" })).toBeNull();
    expect(linkNames("Workspace")).toEqual(["Dashboard"]);
  });

  it("collapses a group and remembers it", () => {
    withPermissions(...EVERYTHING);
    render(<AppSidebar />);
    const header = screen.getByRole("button", { name: "Tools" });
    expect(header.getAttribute("aria-expanded")).toBe("true");

    fireEvent.click(header);
    expect(screen.queryByRole("link", { name: "Reports" })).toBeNull();

    cleanup();
    render(<AppSidebar savedState={savedCookies()} />);
    expect(screen.getByRole("button", { name: "Tools" }).getAttribute("aria-expanded")).toBe(
      "false",
    );
    expect(screen.getByRole("link", { name: "Dashboard" })).toBeTruthy();
  });
});

describe("AppSidebar: footer", () => {
  it("offers Settings, Profile and Logout", () => {
    withPermissions(...EVERYTHING);
    render(<AppSidebar />);

    expect(screen.getByRole("link", { name: "Settings" }).getAttribute("href")).toBe(
      "/settings/general",
    );
    expect(screen.getByRole("link", { name: "Profile" }).getAttribute("href")).toBe("/profile");
    fireEvent.click(screen.getByRole("button", { name: "Logout" }));
    expect(logout).toHaveBeenCalledOnce();
  });

  it("leaves Settings out without a settings permission", () => {
    withPermissions();
    render(<AppSidebar />);

    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    expect(screen.getByRole("link", { name: "Profile" })).toBeTruthy();
  });
});

describe("AppSidebar: width", () => {
  const separator = () => screen.getByRole("separator", { name: "Resize sidebar" });

  it("resizes with the arrow keys within its limits and resets on double-click", () => {
    withPermissions();
    render(<AppSidebar />);
    expect(separator().getAttribute("aria-valuenow")).toBe("224");

    fireEvent.keyDown(separator(), { key: "ArrowRight" });
    expect(separator().getAttribute("aria-valuenow")).toBe("248");
    for (let i = 0; i < 5; i += 1) fireEvent.keyDown(separator(), { key: "ArrowLeft" });
    expect(separator().getAttribute("aria-valuenow")).toBe("200");

    fireEvent.doubleClick(separator());
    expect(separator().getAttribute("aria-valuenow")).toBe("224");
  });

  it("collapses to an icon strip that shows every permitted item, and expands again", () => {
    withPermissions(...EVERYTHING);
    render(<AppSidebar />);
    fireEvent.keyDown(separator(), { key: "ArrowRight" });
    fireEvent.click(screen.getByRole("button", { name: "Tools" }));

    fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
    expect(screen.queryByRole("separator", { name: "Resize sidebar" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Tools" })).toBeNull();
    expect(screen.getByRole("link", { name: "Reports" })).toBeTruthy();

    cleanup();
    render(<AppSidebar savedState={savedCookies()} />);
    fireEvent.click(screen.getByRole("button", { name: "Expand sidebar" }));
    expect(separator().getAttribute("aria-valuenow")).toBe("248");
  });
});

describe("AppSidebar: saved state", () => {
  it("is already in the server markup, so a reload does not flash", () => {
    withPermissions(...EVERYTHING);
    const html = renderToString(<AppSidebar savedState={{ "sidebar.collapsed": "true" }} />);
    expect(html).toContain("Expand sidebar");

    const wide = renderToString(<AppSidebar savedState={{ "sidebar.width": "300" }} />);
    expect(wide).toContain("width:300px");
  });

  it("keeps the current page visible in a collapsed group", () => {
    withPermissions(...EVERYTHING);
    render(<AppSidebar savedState={{ "sidebar.tools.open": "false" }} />);

    expect(linkNames("Tools")).toEqual(["Ask the Net"]);
  });

  it("resets the width with Enter", () => {
    withPermissions();
    render(<AppSidebar />);
    const separator = screen.getByRole("separator", { name: "Resize sidebar" });

    fireEvent.keyDown(separator, { key: "ArrowRight" });
    fireEvent.keyDown(separator, { key: "Enter" });

    expect(separator.getAttribute("aria-valuenow")).toBe("224");
  });
});
