import { describe, expect, it } from "vitest";

import type { AssistantContext } from "../types/ai-assistant";
import {
  isProposalKind,
  parseProposal,
  type ProposalPayload,
} from "./proposal-parsers";

const changes = {
  nodes_added: [],
  nodes_removed: [],
  nodes_changed: [],
  edges_added: [],
  edges_removed: [],
  static_attributes_changed: false,
};

/** A payload each parser accepts; the cases below break one field at a time. */
const VALID: Record<string, Record<string, unknown>> = {
  template: { kind: "template", content: "c", summary: "s", warnings: ["w"] },
  workflow_notes: {
    kind: "workflow_notes",
    notes: "n",
    workflow_id: 1,
    summary: "s",
    base_notes: "b",
    warnings: ["w"],
  },
  query: { kind: "query", query: { source: "x" }, summary: "s" },
  report_outline: {
    kind: "report_outline",
    name: "n",
    description: "d",
    summary: "s",
    sections: [{ id: "a" }],
  },
  section_text: {
    kind: "section_text",
    report_id: 1,
    section_id: "a",
    section_title: "A",
    text: "t",
    summary: "s",
  },
  inventory: {
    kind: "inventory",
    tree: { type: "root", internalLogic: "AND", items: [] },
    total_count: 3,
    summary: "s",
    warnings: ["w"],
  },
  workflow: {
    kind: "workflow",
    summary: "s",
    canvas_nodes: [{ id: "a" }],
    canvas_edges: [],
    canvas_groups: [],
    static_attributes: [],
    changes,
    warnings: [{ node_id: null, code: "c", message: "m" }],
  },
};

const BREAKS: Record<string, [string, Record<string, unknown>][]> = {
  template: [
    ["content", { content: 5 }],
    ["summary", { summary: 5 }],
    ["warnings", { warnings: "w" }],
    ["a warning", { warnings: [1] }],
  ],
  workflow_notes: [
    ["notes", { notes: 5 }],
    ["workflow id", { workflow_id: "1" }],
    ["summary", { summary: 5 }],
    ["base notes", { base_notes: 5 }],
    ["a warning", { warnings: [1] }],
  ],
  query: [
    ["query as text", { query: "x" }],
    ["query as a list", { query: [1] }],
    ["summary", { summary: 5 }],
  ],
  report_outline: [
    ["name", { name: 5 }],
    ["sections as text", { sections: "x" }],
    ["a section", { sections: [1] }],
    ["summary", { summary: 5 }],
    ["description", { description: 5 }],
  ],
  section_text: [
    ["report id", { report_id: "1" }],
    ["section id", { section_id: 5 }],
    ["text", { text: 5 }],
    ["summary", { summary: 5 }],
    ["section title", { section_title: 5 }],
  ],
  inventory: [
    ["tree", { tree: 5 }],
    ["summary", { summary: 5 }],
    ["a warning", { warnings: [1] }],
  ],
  workflow: [
    ["nodes as text", { canvas_nodes: "x" }],
    ["a node", { canvas_nodes: [1] }],
    ["edges", { canvas_edges: "x" }],
    ["groups", { canvas_groups: "x" }],
    ["static attributes", { static_attributes: "x" }],
    ["summary", { summary: 5 }],
    ["no changes", { changes: null }],
    ["changes as a list", { changes: [] }],
    ...Object.keys(changes)
      .filter((key) => key !== "static_attributes_changed")
      .map((key): [string, Record<string, unknown>] => [
        `changes without ${key}`,
        { changes: { ...changes, [key]: "x" } },
      ]),
    ["warnings as text", { warnings: "w" }],
    [
      "a warning without a message",
      { warnings: [{ node_id: null, code: "c" }] },
    ],
    [
      "a warning with a numeric node id",
      { warnings: [{ node_id: 5, code: "c", message: "m" }] },
    ],
  ],
};

function parse(payload: Record<string, unknown>, context?: AssistantContext) {
  return parseProposal(payload as ProposalPayload, context);
}

describe("parseProposal", () => {
  it.each(Object.keys(VALID))(
    "reads a valid %s payload as a pending card",
    (kind) => {
      const read = parse(VALID[kind]);
      expect(read.ok && read.proposal).toMatchObject({
        kind,
        state: "pending",
      });
    },
  );

  describe.each(Object.keys(BREAKS))("%s", (kind) => {
    it.each(BREAKS[kind])("refuses a mistyped %s", (_label, patch) => {
      const read = parse({ ...VALID[kind], ...patch });
      expect(read.ok).toBe(false);
    });
  });

  it("fills the optional text and lists when the server leaves them out", () => {
    const read = parse({
      kind: "workflow_notes",
      notes: "n",
      workflow_id: 1,
    });
    expect(read.ok && read.proposal).toMatchObject({
      summary: "",
      baseNotes: "",
      warnings: [],
    });
    const section = parse({
      kind: "section_text",
      report_id: 1,
      section_id: "a",
      text: "t",
    });
    expect(section.ok && section.proposal).toMatchObject({ sectionTitle: "a" });
  });

  it("keeps a null description and a missing one apart from a mistyped one", () => {
    const read = parse({ ...VALID.report_outline, description: null });
    expect(read.ok && read.proposal).toMatchObject({ description: null });
    const missing = parse({ ...VALID.report_outline, description: undefined });
    expect(missing.ok && missing.proposal).toMatchObject({ description: null });
  });

  it("remembers the editor content a template was based on", () => {
    const context: AssistantContext = {
      surface: "template_editor",
      content: "before",
    } as AssistantContext;
    const read = parse(VALID.template, context);
    expect(read.ok && read.proposal).toMatchObject({ baseContent: "before" });
    const other = parse(VALID.template, undefined);
    expect(other.ok && other.proposal).toMatchObject({ baseContent: "" });
  });

  it("names the card that could not be read and refuses an unknown kind", () => {
    expect(parse({ kind: "query" })).toEqual({
      ok: false,
      error: "The assistant sent a report query that could not be read.",
    });
    expect(parse({ kind: "mystery" })).toEqual({
      ok: false,
      error: "The assistant sent a card this page does not know.",
    });
    expect(parse({})).toMatchObject({ ok: false });
    expect(parse({ kind: "toString" })).toMatchObject({ ok: false });
  });
});

describe("isProposalKind", () => {
  it("accepts only the kinds the table parses", () => {
    expect(isProposalKind("workflow_run")).toBe(true);
    expect(isProposalKind("topology")).toBe(true);
    expect(isProposalKind("constructor")).toBe(false);
    expect(isProposalKind(undefined)).toBe(false);
  });
});

describe("topology proposal", () => {
  it("is parsed into a card with its summary", () => {
    const sent = {
      kind: "topology",
      handle: "res_0123456789ab",
      title: "Neighbours of r1",
      counts: { devices: 2, links: 1 },
    };

    expect(parseProposal(sent as ProposalPayload, undefined)).toMatchObject({
      ok: true,
      proposal: { kind: "topology", summary: "Topology: Neighbours of r1" },
    });
  });
});

describe("workflow proposal layout", () => {
  const payload = {
    kind: "workflow",
    summary: "s",
    canvas_nodes: [],
    changes: {
      nodes_added: [],
      nodes_removed: [],
      nodes_changed: [],
      edges_added: [],
      edges_removed: [],
      static_attributes: [],
      static_attributes_changed: false,
    },
  };

  it.each([
    ["snake", "snake"],
    ["spiral", undefined],
    [null, undefined],
  ])("reads %s as %s", (sent, expected) => {
    const parsed = parseProposal({ ...payload, layout: sent } as ProposalPayload, undefined);
    expect(parsed).toMatchObject({ ok: true, proposal: { kind: "workflow" } });
    expect(parsed.ok && (parsed.proposal as { layout?: string }).layout).toBe(expected);
  });
});
