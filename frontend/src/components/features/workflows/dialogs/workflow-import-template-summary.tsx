"use client";

import { Label } from "@/components/ui/label";

import type { TemplateImportSummary } from "../utils/workflow-import-templates";

interface WorkflowImportTemplateSummaryProps {
  summary: TemplateImportSummary;
}

/** What happens to the templates a file embeds. A name that exists here binds the step to the local
 * template and the file's version is not imported, so that is said plainly. */
export function WorkflowImportTemplateSummary({ summary }: WorkflowImportTemplateSummaryProps) {
  return (
    <div className="grid gap-1.5 rounded-md border p-3 text-xs">
      <Label>Templates</Label>
      {summary.reuse.length > 0 ? (
        <p className="text-muted-foreground">
          Already exist here, so the local template is used and the file&apos;s version is not imported
          (its content is not compared): {summary.reuse.join(", ")}
        </p>
      ) : null}
      {summary.create.length > 0 ? (
        <p className="text-muted-foreground">Will be created: {summary.create.join(", ")}</p>
      ) : null}
    </div>
  );
}
