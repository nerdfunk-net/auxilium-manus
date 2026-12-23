import { describe, expect, it, vi } from "vitest";

import { WORKFLOW_EXPORT_FORMAT } from "../types/workflow-export";
import { SOURCE_REMAP_TYPES } from "../utils/workflow-import";
import { executeWorkflowImportSave } from "./workflow-import-save";

const file = {
  export_format: WORKFLOW_EXPORT_FORMAT,
  exported_at: "",
  name: "W",
  description: null,
  folder: null,
  visibility: "private" as const,
  notes: null,
  canvas_nodes: [
    {
      id: "n1",
      data: { kind: "start-workflow", pluginConfig: { workflow_id: 84, workflow_name: "Backup" } },
    },
  ],
  canvas_edges: [],
  canvas_groups: [],
  static_attributes: [],
  credential_references: [],
  templates: [],
  git_repositories: [],
  reports: [],
};

async function run(databaseIdRemaps?: Parameters<typeof executeWorkflowImportSave>[0]["databaseIdRemaps"]) {
  const createWorkflow = vi.fn().mockResolvedValue({ id: 1 });
  await executeWorkflowImportSave({
    importFile: file,
    reportAccess: { canRead: true, canWrite: true },
    values: { name: "W", description: "", folder: "/", visibility: "private" },
    existingTemplates: [],
    templatesToCreateCount: 0,
    credentialRemap: new Map(),
    sourceRemaps: Object.fromEntries(SOURCE_REMAP_TYPES.map((type) => [type, new Map()])) as never,
    databaseIdRemaps,
    apiCall: vi.fn().mockResolvedValue({}),
    queryClient: { invalidateQueries: vi.fn() } as never,
    createWorkflow,
    updateWorkflow: vi.fn(),
  });
  return createWorkflow.mock.calls[0][0].canvas_nodes[0].data.pluginConfig;
}

describe("executeWorkflowImportSave database ids", () => {
  it("writes the confirmed target id and name into the saved canvas", async () => {
    const config = await run({ workflow_id: new Map([[84, { id: 3, name: "Backup v2" }]]) });
    expect(config).toMatchObject({ workflow_id: 3, workflow_name: "Backup v2" });
  });

  it("writes null for 'leave empty'", async () => {
    const config = await run({ workflow_id: new Map([[84, null]]) });
    expect(config.workflow_id).toBeNull();
  });

  it("leaves the id untouched without a remap", async () => {
    expect((await run()).workflow_id).toBe(84);
  });
});

describe("executeWorkflowImportSave template ids", () => {
  const templateFile = {
    ...file,
    canvas_nodes: [
      { id: "a", data: { kind: "render", pluginConfig: { template_id: 5 } } },
      { id: "b", data: { kind: "render", pluginConfig: { template_id: 6 } } },
    ],
    templates: [
      {
        id: 5,
        name: "embedded",
        description: "",
        notes: "",
        template_type: "jinja2",
        category: "netmiko",
        content: "x",
        variables: {},
        pre_run_commands: [],
        pre_run_use_textfsm: false,
        nautobot_attributes: [],
      },
    ],
  } as never;

  it("matches embedded templates by name and applies the user's choice for the rest, in one pass", async () => {
    const createWorkflow = vi.fn().mockResolvedValue({ id: 1 });
    await executeWorkflowImportSave({
      importFile: templateFile,
      reportAccess: { canRead: true, canWrite: true },
      values: { name: "W", description: "", folder: "/", visibility: "private" },
      // "embedded" exists here as id 6: the file's template 5 becomes 6, and the chosen target for the
      // template the file lacks (6) is 5. A chained rewrite would end with both on the same id.
      existingTemplates: [{ id: 6, name: "embedded" }] as never,
      templatesToCreateCount: 0,
      credentialRemap: new Map(),
      sourceRemaps: Object.fromEntries(SOURCE_REMAP_TYPES.map((type) => [type, new Map()])) as never,
      databaseIdRemaps: { template_id: new Map([[6, { id: 5, name: "chosen" }]]) },
      apiCall: vi.fn().mockResolvedValue({}),
      queryClient: { invalidateQueries: vi.fn() } as never,
      createWorkflow,
      updateWorkflow: vi.fn(),
    });
    const nodes = createWorkflow.mock.calls[0][0].canvas_nodes;
    expect(nodes.map((n: { data: { pluginConfig: { template_id: number } } }) => n.data.pluginConfig.template_id)).toEqual([
      6, 5,
    ]);
  });
});

describe("executeWorkflowImportSave reference defaults of run inputs", () => {
  it("remaps an inventory id and a credential name in static attributes", async () => {
    const createWorkflow = vi.fn().mockResolvedValue({ id: 1 });
    await executeWorkflowImportSave({
      importFile: {
        ...file,
        canvas_nodes: [],
        static_attributes: [
          { name: "inv", type: "reference", ref_kind: "inventory", default: 1, required: false },
          { name: "cred", type: "reference", ref_kind: "credential", default: "lab", required: false },
          { name: "plain", type: "string", default: "keep", required: false },
        ],
      } as never,
      reportAccess: { canRead: true, canWrite: true },
      values: { name: "W", description: "", folder: "/", visibility: "private" },
      existingTemplates: [],
      templatesToCreateCount: 0,
      credentialRemap: new Map([["lab", "mine"]]),
      sourceRemaps: Object.fromEntries(SOURCE_REMAP_TYPES.map((type) => [type, new Map()])) as never,
      databaseIdRemaps: { inventory_id: new Map([[1, { id: 42, name: "Core" }]]) },
      apiCall: vi.fn().mockResolvedValue({}),
      queryClient: { invalidateQueries: vi.fn() } as never,
      createWorkflow,
      updateWorkflow: vi.fn(),
    });
    const saved = createWorkflow.mock.calls[0][0].static_attributes;
    expect(saved.map((a: { default: unknown }) => a.default)).toEqual([42, "mine", "keep"]);
  });
});

describe("executeWorkflowImportSave linked reports", () => {
  const reportTemplate = {
    id: 2,
    name: "layout",
    description: "",
    notes: "",
    template_type: "jinja2",
    category: "report",
    content: "x",
    variables: {},
    pre_run_commands: [],
    pre_run_use_textfsm: false,
    nautobot_attributes: [],
  };
  const reportFile = {
    ...file,
    canvas_nodes: [
      {
        id: "s",
        data: {
          kind: "store-for-report",
          pluginConfig: { linked_reports: [{ report_id: 7, report_name: "Inventory" }] },
        },
      },
    ],
    templates: [reportTemplate],
    reports: [{ id: 7, name: "Inventory", description: null, sections: [], template_id: 2 }],
  } as never;

  async function runReports(canWrite: boolean) {
    const calls: string[] = [];
    const apiCall = vi.fn(async (path: string, init?: RequestInit) => {
      calls.push(`${init?.method} ${path}`);
      if (path === "templates") return { id: 30, name: "layout" };
      if (path === "reports/definitions") {
        return init?.method === "POST" ? { id: 20, name: "Inventory" } : [];
      }
      return {};
    });
    const createWorkflow = vi.fn().mockResolvedValue({ id: 1 });
    const onWarning = vi.fn();
    await executeWorkflowImportSave({
      importFile: reportFile,
      values: { name: "W", description: "", folder: "/", visibility: "private" },
      reportAccess: { canRead: true, canWrite },
      onWarning,
      existingTemplates: [],
      templatesToCreateCount: 0,
      credentialRemap: new Map(),
      sourceRemaps: Object.fromEntries(SOURCE_REMAP_TYPES.map((type) => [type, new Map()])) as never,
      apiCall: apiCall as never,
      queryClient: { invalidateQueries: vi.fn() } as never,
      createWorkflow,
      updateWorkflow: vi.fn(),
    });
    const config = createWorkflow.mock.calls[0][0].canvas_nodes[0].data.pluginConfig;
    return { calls, config, onWarning };
  }

  it("creates the template, then the report, then saves the relinked workflow", async () => {
    const { calls, config } = await runReports(true);
    expect(calls.slice(0, 3)).toEqual([
      "GET reports/definitions",
      "POST templates",
      "POST reports/definitions",
    ]);
    expect(config.linked_reports).toEqual([{ report_id: 20, report_name: "Inventory" }]);
  });

  it("without reports:write creates neither and clears the link with a warning", async () => {
    const { calls, config, onWarning } = await runReports(false);
    expect(calls.filter((call) => call.startsWith("POST"))).toEqual([]);
    expect(config.linked_reports).toEqual([]);
    expect(onWarning).toHaveBeenCalledWith(expect.stringContaining("Inventory"));
  });
});
