import { describe, expect, it, vi } from "vitest";

import type { WorkflowExportReport, WorkflowExportTemplate } from "../types/workflow-export";
import {
  buildWorkflowExportReports,
  collectLinkedReports,
  importLinkedReports,
  linkedReportsInFile,
  parseWorkflowReports,
  planReportImport,
  templatesNeededForImport,
} from "./workflow-reports";

function node(linked: unknown, kind = "store-for-report"): Record<string, unknown> {
  return { id: "n", data: { kind, pluginConfig: { linked_reports: linked } } };
}

function report(overrides: Partial<WorkflowExportReport> = {}): WorkflowExportReport {
  return { id: 7, name: "Inventory", description: null, sections: [], template_id: null, ...overrides };
}

const BOTH = { canRead: true, canWrite: true };
const template = (id: number) => ({ id, name: `t${id}` }) as WorkflowExportTemplate;

function linkedOf(nodes: Record<string, unknown>[]) {
  return (nodes[0].data as { pluginConfig: { linked_reports: unknown } }).pluginConfig.linked_reports;
}

describe("linked reports of a canvas", () => {
  const linked = [{ report_id: 7, report_name: "a" }];
  const nodes = [node(linked), node(linked), node([{ report_id: 9 }], "other")];

  it("collects each link of store-for-report steps once", () => {
    expect(collectLinkedReports(nodes)).toEqual(linked);
  });

  it("ignores a file report that no step links", () => {
    const reports = [report(), report({ id: 8, name: "Unlinked" })];
    expect(linkedReportsInFile({ canvas_nodes: nodes, reports })).toEqual([reports[0]]);
  });
});

describe("linked reports of a generate-report step", () => {
  it("travel with the export like those of store-for-report", () => {
    const linked = [{ report_id: 3, report_name: "Fleet" }];

    expect(collectLinkedReports([node(linked, "generate-report")])).toEqual(linked);
  });
});

describe("buildWorkflowExportReports", () => {
  it("leaves the e-mail recipients and creator out", () => {
    const [built] = buildWorkflowExportReports([
      { ...report(), default_recipients: ["a@example.com"], created_by: 1 } as never,
    ]);
    expect(built).toEqual(report());
  });
});

describe("parseWorkflowReports", () => {
  const section = { id: "a", title: "A", query: { dataset: "inventory" } };

  it("returns [] for a file without reports and keeps a valid one", () => {
    expect(parseWorkflowReports(undefined)).toEqual([]);
    const valid = report({ sections: [section] as never });
    expect(parseWorkflowReports([valid])).toEqual([valid]);
  });

  it.each([
    ["not an array", "x"],
    ["no name", [{ id: 1, name: "", sections: [] }]],
    ["a section without a query", [report({ sections: [{ id: "a", title: "A" }] as never })]],
    ["a duplicate section id", [report({ sections: [section, section] as never })]],
    ["the same name twice", [report(), report({ id: 8 })]],
    ["the same id twice", [report(), report({ name: "Other" })]],
  ])("rejects %s", (_label, raw) => {
    expect(() => parseWorkflowReports(raw)).toThrow(/Import file/);
  });
});

describe("planReportImport", () => {
  it("reuses by name, creates the rest", () => {
    const plan = planReportImport(
      [report(), report({ id: 8, name: "New" })],
      [{ id: 3, name: "Inventory" }],
      BOTH,
    );
    expect(plan.reuse.map((r) => r.name)).toEqual(["Inventory"]);
    expect(plan.create.map((r) => r.name)).toEqual(["New"]);
    expect(plan.skipped).toEqual([]);
  });

  it("skips new reports without reports:write and everything without reports:read", () => {
    const existing = [{ id: 3, name: "Inventory" }];
    const reports = [report(), report({ id: 8, name: "New" })];
    expect(planReportImport(reports, existing, { canRead: true, canWrite: false }).skipped).toEqual([
      reports[1],
    ]);
    expect(planReportImport(reports, existing, { canRead: false, canWrite: true }).skipped).toEqual(
      reports,
    );
  });
});

describe("templatesNeededForImport", () => {
  it("drops a report-only template when its report is not created", () => {
    const templates = [template(1), template(2)];
    const canvas = [{ id: "a", data: { pluginConfig: { template_id: 1 } } }];
    const reports = [report({ template_id: 2 })];
    expect(templatesNeededForImport(templates, canvas, reports, [])).toEqual([templates[0]]);
    expect(templatesNeededForImport(templates, canvas, reports, reports)).toEqual(templates);
  });
});

describe("importLinkedReports", () => {
  const nodes = [
    node([
      { report_id: 7, report_name: "Inventory" },
      { report_id: 8, report_name: "New" },
      { report_id: 99, report_name: "Gone" },
    ]),
  ];

  it("reuses, creates and relinks; clears links the file does not carry", async () => {
    const apiCall = vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>().mockResolvedValue({
      id: 20,
      name: "New",
    });
    const result = await importLinkedReports({
      reports: [report(), report({ id: 8, name: "New", template_id: 2 })],
      nodes,
      access: BOTH,
      existing: [{ id: 3, name: "Inventory" }],
      templateIdRemap: new Map([[2, 30]]),
      reportTemplateIds: new Set([30]),
      apiCall: apiCall as never,
    });
    expect(linkedOf(result.nodes)).toEqual([
      { report_id: 3, report_name: "Inventory" },
      { report_id: 20, report_name: "New" },
    ]);
    const body = JSON.parse(apiCall.mock.calls[0][1]?.body as string);
    expect(body).toEqual({ name: "New", description: null, sections: [], template_id: 30 });
    expect(result.warnings).toEqual([expect.stringContaining("Gone")]);
  });

  it("creates the report without a template that is not a report template", async () => {
    const apiCall = vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>().mockResolvedValue({
      id: 20,
      name: "New",
    });
    const result = await importLinkedReports({
      reports: [report({ id: 8, name: "New", template_id: 2 })],
      nodes: [node([{ report_id: 8, report_name: "New" }])],
      access: BOTH,
      existing: [],
      templateIdRemap: new Map([[2, 30]]),
      reportTemplateIds: new Set(),
      apiCall: apiCall as never,
    });
    expect(JSON.parse(apiCall.mock.calls[0][1]?.body as string).template_id).toBeNull();
    expect(result.warnings).toEqual([expect.stringContaining("template")]);
  });

  it("does not call the API when no step links a report", async () => {
    const apiCall = vi.fn();
    await importLinkedReports({
      reports: [],
      nodes: [node([])],
      access: BOTH,
      existing: [],
      templateIdRemap: new Map(),
      reportTemplateIds: new Set(),
      apiCall,
    });
    expect(apiCall).not.toHaveBeenCalled();
  });
});
