import { describe, expect, it } from "vitest";

import {
  batchTargetId,
  countUnresolvedBatchLinks,
  describeGalleryResult,
  batchTargets,
  orderByBatchDependencies,
  resolveBatchTargets,
} from "./workflow-import-batch";

type Node = Record<string, unknown>;
const node = (pluginConfig: Record<string, unknown>): Node => ({
  id: "n",
  data: { kind: "open-change-request", pluginConfig },
});
const file = (name: string, ...nodes: Node[]) => ({ name, canvas_nodes: nodes });

describe("batchTargets", () => {
  it("offers each file of the batch as a target with a negative, per-file id", () => {
    const targets = batchTargets(["A", "B"]);
    expect(targets).toEqual([
      { id: batchTargetId(0), name: "A" },
      { id: batchTargetId(1), name: "B" },
    ]);
    expect(targets.every((t) => t.id < 0)).toBe(true);
  });
});

describe("orderByBatchDependencies", () => {
  const remaps = {
    deploy_workflow_id: new Map([[7, { id: batchTargetId(1), name: "Deploy" }]]),
  };

  it("imports the workflow another one points at first", () => {
    const files = [file("Stage", node({ deploy_workflow_id: 7 })), file("Deploy")];
    expect(orderByBatchDependencies(files, remaps).map((i) => i.name)).toEqual(["Deploy", "Stage"]);
  });

  it("keeps the order when nothing depends on anything", () => {
    const files = [file("A"), file("B")];
    expect(orderByBatchDependencies(files, {}).map((i) => i.name)).toEqual(["A", "B"]);
  });

  it("does not loop on a cycle", () => {
    const cyc = {
      deploy_workflow_id: new Map([
        [7, { id: batchTargetId(1), name: "B" }],
        [8, { id: batchTargetId(0), name: "A" }],
      ]),
    };
    const files = [file("A", node({ deploy_workflow_id: 7 })), file("B", node({ deploy_workflow_id: 8 }))];
    expect(orderByBatchDependencies(files, cyc)).toHaveLength(2);
  });
});

describe("resolveBatchTargets", () => {
  it("replaces batch ids by the created workflow, and by null when it was not created", () => {
    const remaps = {
      deploy_workflow_id: new Map([
        [7, { id: batchTargetId(1), name: "Deploy" }],
        [8, { id: batchTargetId(2), name: "Skipped" }],
        [9, { id: 55, name: "Real" }],
      ]),
    };
    const out = resolveBatchTargets(remaps, new Map([[batchTargetId(1), 101]]));
    expect(out.deploy_workflow_id.get(7)).toEqual({ id: 101, name: "Deploy" });
    expect(out.deploy_workflow_id.get(8)).toBeNull();
    expect(out.deploy_workflow_id.get(9)).toEqual({ id: 55, name: "Real" });
  });
});

describe("countUnresolvedBatchLinks", () => {
  const remaps = {
    deploy_workflow_id: new Map([[7, { id: batchTargetId(1), name: "Deploy" }]]),
  };
  const stage = file("Stage", node({ deploy_workflow_id: 7 }));

  it("counts a link to a batch file that was not created", () => {
    expect(countUnresolvedBatchLinks(stage, remaps, new Map())).toBe(1);
  });

  it("counts nothing once the target was created, or for a file without such a link", () => {
    expect(countUnresolvedBatchLinks(stage, remaps, new Map([[batchTargetId(1), 5]]))).toBe(0);
    expect(countUnresolvedBatchLinks(file("Other"), remaps, new Map())).toBe(0);
  });
});

describe("describeGalleryResult", () => {
  it("says what was imported, what already existed and what failed, with the reason", () => {
    const text = describeGalleryResult({
      imported: ["A"],
      skipped: ["B"],
      failed: [{ name: "C", message: "Template name conflict" }],
      clearedLinks: 0,
    });
    expect(text).toContain("Imported 1 workflow");
    expect(text).toContain("already exist: B");
    expect(text).toContain("failed: C (Template name conflict)");
  });

  it("warns about links that were left empty", () => {
    expect(
      describeGalleryResult({ imported: ["A"], skipped: [], failed: [], clearedLinks: 2 }),
    ).toContain("2 references to workflows that were not imported were left empty");
  });

  it("is a plain sentence when everything worked", () => {
    expect(describeGalleryResult({ imported: ["A", "B"], skipped: [], failed: [], clearedLinks: 0 })).toBe(
      "Imported 2 workflows.",
    );
  });
});
