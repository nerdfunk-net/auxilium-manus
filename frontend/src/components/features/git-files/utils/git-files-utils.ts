import type { AuthUser } from "@/lib/auth";
import { isSensitiveGitCategory } from "@/lib/git-sensitive-categories";
import { hasPermission, hasRole } from "@/lib/permissions";

import type { GitFileSelection, GitFileFocus } from "../types/git-files";

/** Whether to offer editing in a repository of this category. UX only; the backend enforces it. */
export function canEditRepository(user: AuthUser | null, category: string | undefined): boolean {
  if (!hasPermission(user, "git.files", "write")) return false;
  if (!isSensitiveGitCategory(category)) return true;
  return hasRole(user, "admin");
}

/** A comparison compares exactly two files. */
export const MAX_COMPARE_SELECTION = 2;

const LANGUAGE_BY_EXTENSION: Record<string, string> = {
  json: "json",
  yaml: "yaml",
  yml: "yaml",
  xml: "xml",
  md: "markdown",
  py: "python",
  sh: "shell",
  j2: "jinja",
  jinja: "jinja",
  ini: "ini",
  toml: "ini",
  csv: "plaintext",
};

export function monacoLanguageFor(path: string): string {
  const name = path.split("/").pop() ?? path;
  const dot = name.lastIndexOf(".");
  if (dot <= 0) return "plaintext";
  return LANGUAGE_BY_EXTENSION[name.slice(dot + 1).toLowerCase()] ?? "plaintext";
}

export function selectionKey(item: Pick<GitFileSelection, "path" | "ref">): string {
  return `${item.path}@${item.ref ?? ""}`;
}

export function selectionLabel(item: GitFileSelection): string {
  return item.ref ? `${item.path} @ ${item.shortRef ?? item.ref.slice(0, 8)}` : item.path;
}

/** Adds or removes `item`; adding a third one is refused (the list is returned unchanged). */
export function toggleSelection(
  current: readonly GitFileSelection[],
  item: GitFileSelection,
): GitFileSelection[] {
  const key = selectionKey(item);
  if (current.some((entry) => selectionKey(entry) === key)) {
    return current.filter((entry) => selectionKey(entry) !== key);
  }
  if (current.length >= MAX_COMPARE_SELECTION) return [...current];
  return [...current, item];
}

/**
 * The two sides of a comparison, older first. Click order is kept unless both are commits with a
 * date; a working-tree side is the newest, so it goes right.
 */
export function orderForCompare(
  selection: readonly GitFileSelection[],
): [GitFileSelection | null, GitFileSelection | null] {
  const [first, second] = [selection[0] ?? null, selection[1] ?? null];
  if (!first || !second) return [first, second];
  if (first.ref === null && second.ref !== null) return [second, first];
  if (first.date && second.date && Date.parse(first.date) > Date.parse(second.date)) {
    return [second, first];
  }
  return [first, second];
}

/** True when a click came from a button or checkbox inside a row (the row itself must not react). */
export function isInteractiveTarget(target: EventTarget | null): boolean {
  return target instanceof Element && target.closest("button, [role=checkbox], a, input") !== null;
}

/** The 1-based line to scroll to and mark when it lies inside the text, else null. */
export function resolveFocusLine(text: string, focus: GitFileFocus | undefined): number | null {
  if (!focus) return null;
  const lineCount = text.split("\n").length;
  return focus.line >= 1 && focus.line <= lineCount ? focus.line : null;
}
