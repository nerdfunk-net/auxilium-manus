import { normalizeLinkedReports } from "@/components/features/workflow-steps/store-for-report/config";

export interface GenerateReportConfig {
  /** At most one entry; same shape as store-for-report, so it travels with a workflow export. */
  linked_reports: { report_id: number; report_name: string }[];
  create_pdf: boolean;
  create_csv: boolean;
}

/** Fallbacks mirror `backend/workflow_steps/generate_report/config.py::get_config()`. */
export function normalizeGenerateReportConfig(
  config: Record<string, unknown>,
): GenerateReportConfig {
  return {
    linked_reports: normalizeLinkedReports(config.linked_reports).slice(0, 1),
    create_pdf: config.create_pdf !== false,
    create_csv: config.create_csv === true,
  };
}
