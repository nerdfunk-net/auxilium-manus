import { describe, expect, it } from "vitest";

import { parseDiagramProposal } from "./diagram";

const PAYLOAD = {
  kind: "diagram",
  format: "mermaid",
  title: "Demo",
  source: "flowchart TD\n  A-->B",
};

describe("parseDiagramProposal", () => {
  it("reads a mermaid diagram", () => {
    expect(parseDiagramProposal(PAYLOAD)).toEqual({
      format: "mermaid",
      title: "Demo",
      source: PAYLOAD.source,
    });
  });

  it.each([
    ["another format", { format: "dot" }],
    ["no title", { title: undefined }],
    ["a blank title", { title: "  " }],
    ["an over-long title", { title: "t".repeat(121) }],
    ["an empty source", { source: " " }],
    ["a source that is not text", { source: 3 }],
    ["a huge source", { source: "a".repeat(20_001) }],
  ])("refuses %s", (_name, change) => {
    expect(parseDiagramProposal({ ...PAYLOAD, ...change })).toBeNull();
  });
});
