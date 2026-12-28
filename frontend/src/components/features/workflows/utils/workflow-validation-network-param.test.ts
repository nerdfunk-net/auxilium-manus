import { describe, expect, it } from "vitest";

import type { PersistedCanvasNode } from "../types/workflow-canvas";
import { validateCanvasWorkflow } from "./workflow-validation";

const node = (pluginConfig: Record<string, unknown>) =>
  ({
    id: "n1",
    data: { kind: "batfish-compare-snapshots", title: "Compare", pluginConfig },
  }) as unknown as PersistedCanvasNode;

const OK = { batfish_source_id: "lab", network_source: "run_param", network_param: "net" };

describe("compare step network from a run parameter", () => {
  it("accepts a source with a parameter name", () => {
    expect(validateCanvasWorkflow([node(OK)], []).isValid).toBe(true);
  });

  it.each([
    { ...OK, network_param: " " },
    { ...OK, batfish_source_id: "" },
  ])("refuses a step that could only fail: %o", (config) => {
    const result = validateCanvasWorkflow([node(config)], []);
    expect(result.isValid).toBe(false);
    expect(result.issues.join()).toContain("Compare");
  });
});
