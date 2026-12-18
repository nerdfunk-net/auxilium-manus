import { describe, expect, it } from "vitest";

import { summarizeTemplateImport } from "./workflow-import-templates";

describe("summarizeTemplateImport", () => {
  it("splits the embedded templates into those that exist here and those that will be created", () => {
    expect(summarizeTemplateImport(["a", "b"], ["b", "c"])).toEqual({ reuse: ["b"], create: ["a"] });
  });

  it("lists a name once even when several files of a batch embed it", () => {
    expect(summarizeTemplateImport(["a", "a", "b"], [])).toEqual({ reuse: [], create: ["a", "b"] });
  });
});
