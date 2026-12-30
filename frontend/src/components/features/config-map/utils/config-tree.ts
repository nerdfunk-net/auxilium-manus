import type { MarkmapNode } from "@markmap/core";

import type { ConfigMapData, ConfigNode } from "../types/config-map";

/** Nodes at this depth and deeper start folded: the root is 0, the groups are 1. */
export const DEFAULT_FOLD_DEPTH = 1;

/** What the config says about an interface; it is not the live state of the port. */
export type InterfaceStatus = "up" | "down";

/** An interface is down only with its own "shutdown" line; without one it is up. */
function interfaceStatus(node: ConfigNode): InterfaceStatus | undefined {
  if (!node.text.startsWith("interface ")) return undefined;
  return node.children.some((child) => child.text.trim() === "shutdown") ? "down" : "up";
}

export interface MapTree {
  root: MarkmapNode;
  /** Ids of every node with children that starts folded. */
  defaultFolded: string[];
  /** Ids of the nodes whose own line matches the search. */
  matches: string[];
  /** Ids to fold so that every match is visible; the default folds without a search. */
  folded: string[];
}

/** The lines of a node and everything below it, indented relative to the node. */
export function sectionText(node: ConfigNode): string {
  const lines: string[] = [];
  const collect = (current: ConfigNode) => {
    lines.push(current.text);
    current.children.forEach(collect);
  };
  collect(node);
  const indent = node.text.length - node.text.trimStart().length;
  return lines
    .map((line) => (line.slice(0, indent).trim() === "" ? line.slice(indent) : line))
    .join("\n");
}

interface Item {
  label: string;
  /** Text of the floating window; only for a section or a banner. */
  detail?: string;
  /** What the search looks at. */
  search: string;
  children: Item[];
  status?: InterfaceStatus;
}

function toItem(node: ConfigNode, inherited?: InterfaceStatus): Item {
  // The lines below an interface share its color.
  const status = inherited ?? interfaceStatus(node);
  const isSection = node.children.length > 0 || node.text.includes("\n");
  return {
    label: node.text.split("\n")[0].trim(),
    // A heading is not a config line: its window lists only the lines, and search skips it.
    detail: node.heading
      ? node.children.map(sectionText).join("\n")
      : isSection
        ? sectionText(node)
        : undefined,
    search: node.heading ? "" : node.text,
    children: node.children.map((child) => toItem(child, status)),
    status,
  };
}

export function buildMapTree(data: ConfigMapData, query = ""): MapTree {
  const needle = query.trim().toLowerCase();
  const defaultFolded: string[] = [];
  const folded: string[] = [];
  const matches: string[] = [];

  const visit = (item: Item, id: string, depth: number): [MarkmapNode, boolean] => {
    const hit = needle !== "" && item.search.toLowerCase().includes(needle);
    if (hit) matches.push(id);
    let hitBelow = false;
    const children = item.children.map((child, index) => {
      const [node, found] = visit(child, `${id}.${index}`, depth + 1);
      hitBelow ||= found;
      return node;
    });
    if (children.length > 0) {
      const byDefault = depth >= DEFAULT_FOLD_DEPTH;
      if (byDefault) defaultFolded.push(id);
      const fold = needle === "" ? byDefault : byDefault && !hitBelow;
      if (fold) folded.push(id);
    }
    const text = { type: "text" as const, value: item.label };
    const node: MarkmapNode = {
      id,
      type: "heading",
      content: hit ? [{ type: "strong", children: [text] }] : [text],
      notes: item.detail
        ? [{ block: { type: "code", value: item.detail }, after: 0 }]
        : [],
      data: item.status ? { status: item.status } : {},
      children,
    };
    return [node, hit || hitBelow];
  };

  const [root] = visit(
    {
      label: data.title,
      search: "",
      children: data.groups.map((group) => ({
        label: group.name,
        search: "",
        children: group.children.map((node) => toItem(node)),
      })),
    },
    "n",
    0,
  );
  return { root, defaultFolded, matches, folded };
}
