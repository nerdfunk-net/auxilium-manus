import type { ReportSection } from "@/components/features/reports/types/report-definition";
import type { TemplateExportPayload } from "@/components/features/templates/types/template-export";

import type { StaticAttributeDef, WorkflowVisibility } from "./workflow-persistence";

export const WORKFLOW_EXPORT_FORMAT = "auxilium-workflow-v1" as const;

export type WorkflowExportCredentialVisibility = "global" | "private";

export interface WorkflowExportCredentialRef {
  name: string;
  visibility: WorkflowExportCredentialVisibility;
  /** App username of the private credential owner; null for global. */
  owner_username: string | null;
}

/** Full template body plus source-system id for remapping canvas template_id. */
export interface WorkflowExportTemplate extends TemplateExportPayload {
  id: number;
}

/** Name and category of a git repository the canvas points at by id, so an import can match by name. */
export interface WorkflowExportGitRepositoryRef {
  id: number;
  name: string;
  category: string;
}

/** A report linked to a `store-for-report` or `generate-report` step. Recipients and collected data are not exported. */
export interface WorkflowExportReport {
  /** Source-system id, for rewriting the step's link. */
  id: number;
  name: string;
  description: string | null;
  sections: ReportSection[];
  /** Id of an entry in `templates`, or null for the default report template. */
  template_id: number | null;
}

export interface WorkflowExportFile {
  export_format: typeof WORKFLOW_EXPORT_FORMAT;
  exported_at: string;
  name: string;
  description: string | null;
  folder: string | null;
  visibility: WorkflowVisibility;
  /** Wiki markdown notes only — the wiki's Changes audit trail is never exported. */
  notes: string | null;
  canvas_nodes: Record<string, unknown>[];
  canvas_edges: Record<string, unknown>[];
  canvas_groups: Record<string, unknown>[];
  static_attributes: StaticAttributeDef[];
  credential_references: WorkflowExportCredentialRef[];
  templates: WorkflowExportTemplate[];
  /** Legacy files and gallery files may not carry it. */
  git_repositories: WorkflowExportGitRepositoryRef[];
  /** Empty for files without linked reports. */
  reports: WorkflowExportReport[];
}
