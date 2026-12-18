import { describe, expect, it } from "vitest";

import { WORKFLOW_EXPORT_FORMAT } from "../types/workflow-export";
import { buildGitRepositoryExportRefs } from "./workflow-export";
import { buildDatabaseIdRemapRequirements, parseWorkflowExportFile } from "./workflow-import";
import { DATABASE_ID_REFERENCE_KINDS } from "./workflow-reference-kinds";

const GIT = DATABASE_ID_REFERENCE_KINDS.find((k) => k.configKey === "git_repository_id")!;
const node = (pluginConfig: Record<string, unknown>) => ({ id: "n", data: { kind: "x", pluginConfig } });

describe("git repository sidecar", () => {
  it("is parsed from the file, dropping malformed entries; legacy files have none", () => {
    const base = { export_format: WORKFLOW_EXPORT_FORMAT, name: "W", canvas_nodes: [], canvas_edges: [], canvas_groups: [] };
    expect(parseWorkflowExportFile(base).git_repositories).toEqual([]);
    const parsed = parseWorkflowExportFile({
      ...base,
      git_repositories: [
        { id: 4, name: "configs", category: "device_configs" },
        { id: "x", name: "bad" },
        { id: 5, name: "" },
        null,
      ],
    });
    expect(parsed.git_repositories).toEqual([{ id: 4, name: "configs", category: "device_configs" }]);
  });

  it("is built for the referenced ids only, skipping unknown repositories", () => {
    const refs = buildGitRepositoryExportRefs(
      [4, 9],
      [
        { id: 4, name: "configs", category: "device_configs" },
        { id: 5, name: "other", category: "templates" },
      ] as never,
    );
    expect(refs).toEqual([{ id: 4, name: "configs", category: "device_configs" }]);
  });
});

describe("names from the sidecar", () => {
  it("suggests the repository of the same name when the step stores no name", () => {
    const [req] = buildDatabaseIdRemapRequirements(
      [node({ git_repository_id: 4 })],
      GIT,
      [{ id: 11, name: "configs" }],
      new Map([[4, "configs"]]),
    );
    expect(req).toEqual({ id: 4, name: "configs", suggestedId: 11 });
  });

  it("without a name nothing is suggested, even if the same id exists", () => {
    const [req] = buildDatabaseIdRemapRequirements([node({ git_repository_id: 4 })], GIT, [{ id: 4, name: "x" }]);
    expect(req).toEqual({ id: 4, name: null, suggestedId: null });
  });
});
