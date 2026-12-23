"use client";

import { Label } from "@/components/ui/label";

import type { ReportImportPlan } from "../utils/workflow-reports";

/** What happens to the reports a file embeds. */
export function WorkflowImportReportSummary({
  plan,
  loadFailed,
}: {
  plan: ReportImportPlan;
  loadFailed: boolean;
}) {
  if (loadFailed) {
    return (
      <p className="text-xs text-destructive">
        The existing reports could not be loaded, so the workflow cannot be imported now. Close the
        dialog and try again.
      </p>
    );
  }
  if (plan.reuse.length + plan.create.length + plan.skipped.length === 0) return null;
  const names = (reports: ReportImportPlan["reuse"]) => reports.map((r) => r.name).join(", ");
  return (
    <div className="grid gap-1.5 rounded-md border p-3 text-xs">
      <Label>Reports</Label>
      {plan.reuse.length > 0 ? (
        <p className="text-muted-foreground">
          Already exist here, so the local report is linked and the file&apos;s version is not
          imported: {names(plan.reuse)}
        </p>
      ) : null}
      {plan.create.length > 0 ? (
        <p className="text-muted-foreground">Will be created: {names(plan.create)}</p>
      ) : null}
      {plan.skipped.length > 0 ? (
        <p className="text-destructive">
          Not imported, and the link is removed (needs reports:read and reports:write):{" "}
          {names(plan.skipped)}
        </p>
      ) : null}
    </div>
  );
}
