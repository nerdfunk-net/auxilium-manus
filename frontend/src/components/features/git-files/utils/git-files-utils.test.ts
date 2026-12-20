import { describe, expect, it } from "vitest";

import {
  canEditRepository,
  orderForCompare,
  resolveFocusLine,
  monacoLanguageFor,
  selectionLabel,
  toggleSelection,
} from "./git-files-utils";

const a = { path: "a.cfg", ref: null };
const b = { path: "b.cfg", ref: null };
const c = { path: "c.cfg", ref: null };

describe("toggleSelection", () => {
  it("adds and removes an item", () => {
    const one = toggleSelection([], a);
    expect(one).toEqual([a]);
    expect(toggleSelection(one, a)).toEqual([]);
  });

  it("refuses a third item", () => {
    const two = toggleSelection(toggleSelection([], a), b);
    expect(toggleSelection(two, c)).toEqual([a, b]);
  });

  it("treats the same path at different commits as different items", () => {
    const old = { path: "a.cfg", ref: "abc", shortRef: "abc" };
    expect(toggleSelection([a], old)).toEqual([a, old]);
  });
});

describe("helpers", () => {
  it("guesses the Monaco language", () => {
    expect(monacoLanguageFor("x/y.yaml")).toBe("yaml");
    expect(monacoLanguageFor("x/router.cfg")).toBe("plaintext");
    expect(monacoLanguageFor(".gitignore")).toBe("plaintext");
  });

  it("labels a version with its short commit", () => {
    expect(selectionLabel({ path: "a", ref: "1234567890", shortRef: "12345678" })).toBe(
      "a @ 12345678",
    );
    expect(selectionLabel(a)).toBe("a.cfg");
  });

  it("orders a comparison oldest first", () => {
    const old = { path: "a", ref: "1", date: "2026-01-01T00:00:00Z" };
    const recent = { path: "a", ref: "2", date: "2026-02-01T00:00:00Z" };
    const tree = { path: "a", ref: null };
    expect(orderForCompare([recent, old])).toEqual([old, recent]);
    expect(orderForCompare([old, recent])).toEqual([old, recent]);
    expect(orderForCompare([tree, old])).toEqual([old, tree]);
    expect(orderForCompare([tree, recent])).toEqual([recent, tree]);
    expect(orderForCompare([old])).toEqual([old, null]);
  });
});

describe("resolveFocusLine", () => {
  const text = "hostname r1\nntp server 10.0.0.1\nNTP server 10.0.0.2\n";

  it("returns a given line inside the text and refuses one outside it", () => {
    expect(resolveFocusLine(text, { line: 2 })).toBe(2);
    expect(resolveFocusLine(text, { line: 0 })).toBeNull();
    expect(resolveFocusLine(text, { line: 99 })).toBeNull();
  });

  it("marks nothing without a focus", () => {
    expect(resolveFocusLine(text, undefined)).toBeNull();
  });
});

describe("canEditRepository", () => {
  const user = (permissions: string[], roles: string[] = []) => ({
    id: 1,
    username: "alice",
    is_active: true,
    must_change_password: false,
    roles,
    permissions,
  });

  it("needs git.files:write", () => {
    expect(canEditRepository(user([]), "device_configs")).toBe(false);
    expect(canEditRepository(user(["git.files:read"]), "device_configs")).toBe(false);
    expect(canEditRepository(user(["git.files:write"]), "device_configs")).toBe(true);
  });

  it.each(["templates", "agent", "workflow_steps", "workflows", "cicd_pipeline"])(
    "keeps %s with an administrator",
    (category) => {
      expect(canEditRepository(user(["git.files:write"]), category)).toBe(false);
      expect(canEditRepository(user(["git.files:write"], ["admin"]), category)).toBe(true);
    },
  );

  it.each(["device_configs", "cockpit_configs", "csv_imports", "csv_exports", "batfish"])(
    "lets a writer edit %s",
    (category) => {
      expect(canEditRepository(user(["git.files:write"]), category)).toBe(true);
    },
  );

  it("does not let an admin without the write permission edit", () => {
    expect(canEditRepository(user([], ["admin"]), "templates")).toBe(false);
  });

  it("treats a repository with no known category as ordinary, and a missing user as nobody", () => {
    expect(canEditRepository(null, "device_configs")).toBe(false);
    expect(canEditRepository(user(["git.files:write"]), undefined)).toBe(true);
  });
});
