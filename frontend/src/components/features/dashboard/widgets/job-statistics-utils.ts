import type { JobStatisticsSummaryItem } from "@/components/features/dashboard/types/statistics-api";
import type { WidgetSettings } from "@/components/features/dashboard/types/dashboard";

export interface JobStatisticsSelection {
  workflowId: number;
  /** "" = the rows recorded without a name. */
  statistic: string;
}

/** Select value of one (workflow, statistic) pair. */
export function selectionKey(selection: JobStatisticsSelection): string {
  return `${selection.workflowId}|${selection.statistic}`;
}

export function parseSelectionKey(key: string): JobStatisticsSelection | null {
  const at = key.indexOf("|");
  const workflowId = Number(key.slice(0, at));
  return at > 0 && Number.isInteger(workflowId)
    ? { workflowId, statistic: key.slice(at + 1) }
    : null;
}

/** Label of a pair: the workflow, plus the statistic name when it has one. */
export function selectionLabel(job: JobStatisticsSummaryItem): string {
  return job.statistic ? `${job.workflow_name} - ${job.statistic}` : job.workflow_name;
}

export function isListed(
  jobs: readonly JobStatisticsSummaryItem[],
  selection: JobStatisticsSelection,
): boolean {
  return jobs.some(
    (job) => job.workflow_id === selection.workflowId && job.statistic === selection.statistic,
  );
}

/**
 * The pair a card shows: the saved one when it still has data; a card saved before statistics had
 * names (workflow only) takes the first statistic of that workflow; otherwise the first pair.
 */
export function resolveSelection(
  jobs: readonly JobStatisticsSummaryItem[],
  settings: WidgetSettings | undefined,
): JobStatisticsSelection | null {
  const workflowId = typeof settings?.workflowId === "number" ? settings.workflowId : null;
  const statistic = typeof settings?.statistic === "string" ? settings.statistic : null;
  const ofWorkflow = jobs.filter((job) => job.workflow_id === workflowId);
  const match =
    ofWorkflow.find((job) => job.statistic === statistic) ?? ofWorkflow[0] ?? jobs[0];
  return match ? { workflowId: match.workflow_id, statistic: match.statistic } : null;
}
