import { describe, expect, it } from "vitest";

import { SENSITIVE_GIT_WRITE_CATEGORIES, isSensitiveGitCategory } from "./git-sensitive-categories";

describe("isSensitiveGitCategory", () => {
  it("is the planned list", () => {
    expect([...SENSITIVE_GIT_WRITE_CATEGORIES].sort()).toEqual([
      "agent",
      "cicd_pipeline",
      "templates",
      "workflow_steps",
      "workflows",
    ]);
  });

  it.each(["templates", "Templates", " workflows "])("recognises %s", (category) => {
    expect(isSensitiveGitCategory(category)).toBe(true);
  });

  it.each(["device_configs", "batfish", "", undefined, null])("does not flag %s", (category) => {
    expect(isSensitiveGitCategory(category)).toBe(false);
  });
});
