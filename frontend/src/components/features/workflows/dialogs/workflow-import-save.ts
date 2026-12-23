import type { QueryClient } from "@tanstack/react-query";

import type { Template, TemplateListItem } from "@/components/features/templates/types";
import { queryKeys } from "@/lib/query-keys";

import type { WorkflowExportFile } from "../types/workflow-export";
import type {
  WorkflowNotesResponse,
  WorkflowResponse,
} from "../types/workflow-persistence";
import {
  applyDatabaseIdRemap,
  applyStringFieldRemap,
  resolveWorkflowTemplatesOnImport,
  SOURCE_CONFIG_KEY_BY_TYPE,
  type ReferenceTarget,
  type SourceRemapType,
} from "../utils/workflow-import";
import {
  applyNodesToStaticAttributes,
  staticAttributeReferenceNodes,
} from "../utils/workflow-import-static-attributes";
import {
  fetchExistingReports,
  importLinkedReports,
  linkedReportsInFile,
  planReportImport,
  templatesNeededForImport,
  type ReportAccess,
} from "../utils/workflow-reports";
import { DATABASE_ID_REFERENCE_KINDS } from "../utils/workflow-reference-kinds";
import { sanitizeCanvasEdgeRows, sanitizeCanvasNodeRows } from "../utils/canvas-allow-list";
import type { WorkflowImportFormValues } from "./workflow-import-schema";

export { SOURCE_CONFIG_KEY_BY_TYPE, type SourceRemapType };

interface WorkflowImportSavePayload {
  name: string;
  description?: string;
  folder: string;
  visibility: WorkflowImportFormValues["visibility"];
  canvas_nodes: WorkflowExportFile["canvas_nodes"];
  canvas_edges: WorkflowExportFile["canvas_edges"];
  canvas_groups: WorkflowExportFile["canvas_groups"];
  static_attributes: WorkflowExportFile["static_attributes"];
}

interface ExecuteWorkflowImportSaveArgs {
  importFile: WorkflowExportFile;
  values: WorkflowImportFormValues;
  overwriteId?: number;
  existingTemplates: TemplateListItem[];
  templatesToCreateCount: number;
  credentialRemap: Map<string, string>;
  sourceRemaps: Record<SourceRemapType, Map<string, string>>;
  /** Per config key (`workflow_id`, `inventory_id`, ...): old id -> target, or null for "leave empty". */
  databaseIdRemaps?: Record<string, ReadonlyMap<number, ReferenceTarget | null>>;
  apiCall: <T>(path: string, init?: RequestInit) => Promise<T>;
  queryClient: QueryClient;
  createWorkflow: (payload: WorkflowImportSavePayload) => Promise<WorkflowResponse>;
  updateWorkflow: (args: {
    id: number;
    data: WorkflowImportSavePayload;
  }) => Promise<WorkflowResponse>;
  reportAccess: ReportAccess;
  /** Things the user should know about that did not stop the import. */
  onWarning?: (message: string) => void;
}

export async function executeWorkflowImportSave({
  importFile,
  values,
  overwriteId,
  existingTemplates,
  templatesToCreateCount,
  credentialRemap,
  sourceRemaps,
  databaseIdRemaps = {},
  apiCall,
  queryClient,
  createWorkflow,
  updateWorkflow,
  reportAccess,
  onWarning,
}: ExecuteWorkflowImportSaveArgs): Promise<WorkflowResponse> {
  // Decide which reports are created first: a report's template is only imported with its report.
  const linkedReports = linkedReportsInFile(importFile);
  const existingReports = await fetchExistingReports(linkedReports, reportAccess, apiCall);
  const reportPlan = planReportImport(linkedReports, existingReports, reportAccess);
  const exportedTemplates = templatesNeededForImport(
    importFile.templates,
    importFile.canvas_nodes,
    importFile.reports,
    reportPlan.create,
  );

  const templateIdRemap = await resolveWorkflowTemplatesOnImport({
    exportedTemplates,
    existingTemplates,
    createTemplate: (payload) =>
      apiCall<Template>("templates", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }),
  });

  if (templatesToCreateCount > 0) {
    await queryClient.invalidateQueries({
      queryKey: queryKeys.templates.all,
    });
  }

  // Template ids come from two places: templates the file embeds (matched by name or created above)
  // and ids the user chose for templates it does not carry. One combined map, so the id a first
  // rewrite produces is never rewritten again.
  const templateRemap = new Map<number, ReferenceTarget | null>(databaseIdRemaps.template_id ?? []);
  for (const [oldId, newId] of templateIdRemap) templateRemap.set(oldId, { id: newId, name: "" });
  const remaps: Record<string, ReadonlyMap<number, ReferenceTarget | null>> = {
    ...databaseIdRemaps,
    template_id: templateRemap,
  };

  const applyRemaps = (nodes: Record<string, unknown>[]): Record<string, unknown>[] => {
    let remapped = applyStringFieldRemap(nodes, "credential_reference", credentialRemap);
    for (const [sourceType, configKey] of Object.entries(SOURCE_CONFIG_KEY_BY_TYPE) as [
      SourceRemapType,
      string,
    ][]) {
      remapped = applyStringFieldRemap(remapped, configKey, sourceRemaps[sourceType]);
    }
    for (const kind of DATABASE_ID_REFERENCE_KINDS) {
      const remap = remaps[kind.configKey];
      if (remap) remapped = applyDatabaseIdRemap(remapped, kind, remap);
    }
    return remapped;
  };

  const reportTemplateIds = new Set(
    exportedTemplates.flatMap((exported) => {
      const local = existingTemplates.find((template) => template.name === exported.name);
      const id = templateIdRemap.get(exported.id);
      return id !== undefined && (local ?? exported).category === "report" ? [id] : [];
    }),
  );
  const reportImport = await importLinkedReports({
    reports: linkedReports,
    nodes: applyRemaps(importFile.canvas_nodes),
    access: reportAccess,
    existing: existingReports,
    templateIdRemap,
    reportTemplateIds,
    apiCall,
  });
  if (reportPlan.create.length > 0) {
    await queryClient.invalidateQueries({ queryKey: queryKeys.reports.definitions() });
  }
  reportImport.warnings.forEach((warning) => onWarning?.(warning));
  const canvasNodes = reportImport.nodes;
  // Reference defaults of the run inputs (an inventory id, a credential name) are remapped the same way.
  const staticAttributes = applyNodesToStaticAttributes(
    importFile.static_attributes,
    applyRemaps(staticAttributeReferenceNodes(importFile.static_attributes)),
  );

  const payload: WorkflowImportSavePayload = {
    name: values.name,
    description: values.description,
    folder: values.folder || "/",
    visibility: values.visibility,
    // Last gate before the backend stores it (see canvas-allow-list.ts).
    canvas_nodes: sanitizeCanvasNodeRows(canvasNodes),
    canvas_edges: sanitizeCanvasEdgeRows(importFile.canvas_edges),
    canvas_groups: importFile.canvas_groups,
    static_attributes: staticAttributes,
  };

  const workflow =
    overwriteId !== undefined
      ? await updateWorkflow({ id: overwriteId, data: payload })
      : await createWorkflow(payload);

  // Notes live outside WorkflowCreate/WorkflowUpdate (see WorkflowNotesUpdate
  // in backend/models/workflows.py) — set via the dedicated endpoint. The
  // wiki's Changes audit trail is intentionally never touched by import.
  await apiCall<WorkflowNotesResponse>(`workflows/${workflow.id}/notes`, {
    method: "PATCH",
    body: JSON.stringify({ notes: importFile.notes }),
  });
  await queryClient.invalidateQueries({
    queryKey: queryKeys.workflows.detail(workflow.id),
  });
  return workflow;
}
