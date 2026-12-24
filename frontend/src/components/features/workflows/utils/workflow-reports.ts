/**
 * Reports linked to a `store-for-report` or `generate-report` step travel with the workflow export. Only the report
 * definition (and its template) is exported, never collected data, snapshots or e-mail recipients.
 * On import a report is matched by name; an existing one is used unchanged.
 */
import type {
  ReportDefinition,
  ReportDefinitionSummary,
} from "@/components/features/reports/types/report-definition";
import {
  normalizeLinkedReports,
  type LinkedReport,
} from "@/components/features/workflow-steps/store-for-report/config";

import type { WorkflowExportReport, WorkflowExportTemplate } from "../types/workflow-export";
import { collectTemplateIdsFromCanvas, toNumericId } from "./workflow-export";

const REPORT_STEP_KINDS: readonly unknown[] = ["store-for-report", "generate-report"];

export interface ReportAccess {
  canRead: boolean;
  canWrite: boolean;
}

export interface ReportImportPlan {
  reuse: WorkflowExportReport[];
  create: WorkflowExportReport[];
  /** Not imported for lack of permission; links to them are removed. */
  skipped: WorkflowExportReport[];
}

type ExistingReport = Pick<ReportDefinitionSummary, "id" | "name">;
type CanvasNode = Record<string, unknown>;

function linkedReportsOf(node: CanvasNode): LinkedReport[] {
  const data = node.data as { kind?: unknown; pluginConfig?: Record<string, unknown> } | undefined;
  if (!data || !REPORT_STEP_KINDS.includes(data.kind)) return [];
  return normalizeLinkedReports(data.pluginConfig?.linked_reports);
}

/** Every report any step links, once, ordered by id. */
export function collectLinkedReports(nodes: CanvasNode[]): LinkedReport[] {
  const links = normalizeLinkedReports(nodes.flatMap(linkedReportsOf));
  return links.sort((a, b) => a.report_id - b.report_id);
}

/** The file's reports that a step links. Others are never imported. */
export function linkedReportsInFile(file: {
  canvas_nodes: CanvasNode[];
  reports: readonly WorkflowExportReport[];
}): WorkflowExportReport[] {
  const linked = new Set(collectLinkedReports(file.canvas_nodes).map((link) => link.report_id));
  return file.reports.filter((report) => linked.has(report.id));
}

export function buildWorkflowExportReports(
  definitions: ReportDefinition[],
): WorkflowExportReport[] {
  return definitions.map(({ id, name, description, sections, template_id }) => ({
    id,
    name,
    description,
    sections,
    template_id,
  }));
}

// The limits of ReportSection in backend/models/report_definitions.py: a file the backend would
// refuse is rejected here, before the import has created anything.
const SECTION_ID_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const MAX_SECTIONS = 20;
const MAX_SECTION_TITLE = 200;

function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {};
}

function areUsableSections(sections: unknown): sections is WorkflowExportReport["sections"] {
  if (!Array.isArray(sections) || sections.length > MAX_SECTIONS) return false;
  const ids = new Set<string>();
  return sections.every((item) => {
    const { id, title, query } = asRecord(item);
    if (typeof id !== "string" || !SECTION_ID_RE.test(id) || ids.has(id)) return false;
    ids.add(id);
    const dataset = asRecord(query).dataset;
    const titled = typeof title === "string" && title !== "" && title.length <= MAX_SECTION_TITLE;
    return titled && typeof dataset === "string" && dataset !== "";
  });
}

function parseReport(item: unknown): WorkflowExportReport {
  const record = asRecord(item);
  const id = toNumericId(record.id);
  const name = typeof record.name === "string" ? record.name.trim() : "";
  if (!Number.isInteger(id) || id <= 0 || !name) {
    throw new Error("Import file has a report without an id or a name.");
  }
  if (!areUsableSections(record.sections)) {
    throw new Error(`Import file has invalid sections in report "${name}".`);
  }
  const templateId = toNumericId(record.template_id);
  return {
    id,
    name,
    description: typeof record.description === "string" ? record.description : null,
    sections: record.sections,
    template_id: Number.isInteger(templateId) && templateId > 0 ? templateId : null,
  };
}

/** Throws on a report that cannot be imported, and on two with the same id or name. */
export function parseWorkflowReports(raw: unknown): WorkflowExportReport[] {
  if (raw === undefined || raw === null) return [];
  if (!Array.isArray(raw)) throw new Error('Import file has an invalid "reports" array.');
  const reports = raw.map(parseReport);
  const unique = (values: unknown[]) => new Set(values).size === values.length;
  if (!unique(reports.map((r) => r.id)) || !unique(reports.map((r) => r.name))) {
    throw new Error("Import file lists the same report more than once.");
  }
  return reports;
}

export function planReportImport(
  reports: readonly WorkflowExportReport[],
  existing: readonly ExistingReport[],
  access: ReportAccess,
): ReportImportPlan {
  const plan: ReportImportPlan = { reuse: [], create: [], skipped: [] };
  const names = new Set(existing.map((report) => report.name));
  for (const report of reports) {
    if (!access.canRead) plan.skipped.push(report);
    else if (names.has(report.name)) plan.reuse.push(report);
    else if (access.canWrite) plan.create.push(report);
    else plan.skipped.push(report);
  }
  return plan;
}

/** The embedded templates an import needs: a report's template only when that report is created. */
export function templatesNeededForImport(
  templates: WorkflowExportTemplate[],
  nodes: CanvasNode[],
  reports: readonly WorkflowExportReport[],
  created: readonly WorkflowExportReport[],
): WorkflowExportTemplate[] {
  const usedByCanvas = new Set(collectTemplateIdsFromCanvas(nodes));
  const usedByReports = new Set(reports.map((report) => report.template_id));
  const usedByCreated = new Set(created.map((report) => report.template_id));
  return templates.filter(
    (t) => usedByCanvas.has(t.id) || !usedByReports.has(t.id) || usedByCreated.has(t.id),
  );
}

function relink(nodes: CanvasNode[], targets: ReadonlyMap<number, ExistingReport>): CanvasNode[] {
  return nodes.map((node) => {
    const linked = linkedReportsOf(node);
    if (linked.length === 0) return node;
    const data = node.data as { pluginConfig: Record<string, unknown> };
    const next = linked.flatMap((link) => {
      const target = targets.get(link.report_id);
      return target ? [{ report_id: target.id, report_name: target.name }] : [];
    });
    return {
      ...node,
      data: { ...data, pluginConfig: { ...data.pluginConfig, linked_reports: next } },
    };
  });
}

type ApiCall = <T>(path: string, init?: RequestInit) => Promise<T>;

/** The local reports, fetched only when the file carries reports and the user may read them. */
export async function fetchExistingReports(
  reports: readonly WorkflowExportReport[],
  access: ReportAccess,
  apiCall: ApiCall,
): Promise<ReportDefinitionSummary[]> {
  if (reports.length === 0 || !access.canRead) return [];
  return apiCall<ReportDefinitionSummary[]>("reports/definitions", { method: "GET" });
}

interface ImportLinkedReportsArgs {
  reports: readonly WorkflowExportReport[];
  nodes: CanvasNode[];
  access: ReportAccess;
  existing: readonly ExistingReport[];
  /** Template id in the file -> local template id. */
  templateIdRemap: ReadonlyMap<number, number>;
  /** Local ids of templates a report may use (category "report"). */
  reportTemplateIds: ReadonlySet<number>;
  apiCall: ApiCall;
}

/** Create the missing reports and point the steps' links at the local ones. */
export async function importLinkedReports({
  reports,
  nodes,
  access,
  existing,
  templateIdRemap,
  reportTemplateIds,
  apiCall,
}: ImportLinkedReportsArgs): Promise<{ nodes: CanvasNode[]; warnings: string[] }> {
  const links = nodes.flatMap(linkedReportsOf);
  if (links.length === 0) return { nodes, warnings: [] };

  const plan = planReportImport(reports, existing, access);
  const warnings: string[] = [];
  const targets = new Map<number, ExistingReport>();
  for (const report of plan.reuse) {
    const match = existing.find((candidate) => candidate.name === report.name);
    if (match) targets.set(report.id, match);
  }

  for (const report of plan.create) {
    const mapped = report.template_id === null ? undefined : templateIdRemap.get(report.template_id);
    const templateId = mapped !== undefined && reportTemplateIds.has(mapped) ? mapped : null;
    if (report.template_id !== null && templateId === null) {
      warnings.push(
        `Report "${report.name}" was created with the default template: its own template could not be used.`,
      );
    }
    const created = await apiCall<ReportDefinition>("reports/definitions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: report.name,
        description: report.description,
        sections: report.sections,
        template_id: templateId,
      }),
    });
    targets.set(report.id, created);
  }

  const lost = new Set(links.filter((l) => !targets.has(l.report_id)).map((l) => l.report_name));
  if (lost.size > 0) {
    warnings.push(`Report links removed (not imported): ${[...lost].join(", ")}.`);
  }
  return { nodes: relink(nodes, targets), warnings };
}
