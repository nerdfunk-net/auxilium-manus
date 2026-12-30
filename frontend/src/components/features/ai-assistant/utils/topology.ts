import { RESULT_HANDLE } from "./result-handle";

export interface TopologyProposalData {
  handle: string;
  title: string;
  counts: Record<"devices" | "links", number>;
}

export interface TopologyData {
  title: string;
  source: string;
  notes: string[];
}

/** The server draws at most 100 devices and 200 links, well below this (Mermaid's own limit). */
const MAX_SOURCE_CHARS = 50_000;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function count(value: unknown): number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0
    ? value
    : 0;
}

/** The proposal payload of a topology card, or null when the card cannot be built from it. */
export function parseTopologyProposal(
  input: object,
): TopologyProposalData | null {
  const { handle, title, counts } = input as Record<string, unknown>;
  if (
    typeof handle !== "string" ||
    !RESULT_HANDLE.test(handle) ||
    !isRecord(counts)
  ) {
    return null;
  }
  return {
    handle,
    title: typeof title === "string" ? title.slice(0, 200) : "",
    counts: { devices: count(counts.devices), links: count(counts.links) },
  };
}

/** The server's answer, or null when nothing can be drawn from it. */
export function parseTopologyResponse(raw: unknown): TopologyData | null {
  if (!isRecord(raw)) {
    return null;
  }
  const { title, source, notes } = raw;
  if (
    typeof source !== "string" ||
    !source.trim() ||
    source.length > MAX_SOURCE_CHARS
  ) {
    return null;
  }
  return {
    title: typeof title === "string" ? title : "",
    source,
    notes: Array.isArray(notes)
      ? notes.filter((note): note is string => typeof note === "string")
      : [],
  };
}
