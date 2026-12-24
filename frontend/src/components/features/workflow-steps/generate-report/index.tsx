"use client";

import { useCallback, useMemo } from "react";

import type {
  PluginConfigPanelProps,
  PluginUIComponent,
} from "@/components/features/workflows/types/plugin-ui";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useReportDefinitionsQuery } from "@/hooks/queries/use-report-definitions-query";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { CheckboxField } from "../shared/checkbox-field";
import { normalizeGenerateReportConfig } from "./config";
import { GenerateReportHelpPanel } from "./help-panel";

function GenerateReportConfigPanel({
  config,
  onChange,
}: PluginConfigPanelProps) {
  const user = useAuthStore((state) => state.user);
  const canRead = hasPermission(user, "reports", "read");
  const { data, isError } = useReportDefinitionsQuery({ enabled: canRead });
  const values = useMemo(() => normalizeGenerateReportConfig(config), [config]);
  const selected = values.linked_reports[0];

  const patch = useCallback(
    (next: Record<string, unknown>) => onChange({ ...values, ...next }),
    [values, onChange],
  );

  // The chosen report stays listed when it cannot be read or was deleted.
  const options = useMemo(() => {
    const known = (data ?? []).map((r) => ({
      report_id: r.id,
      report_name: r.name,
    }));
    const missing =
      selected && !known.some((r) => r.report_id === selected.report_id);
    return missing ? [selected, ...known] : known;
  }, [data, selected]);

  const handleReport = useCallback(
    (value: string) => {
      const report = options.find((r) => String(r.report_id) === value);
      if (report) patch({ linked_reports: [report] });
    },
    [options, patch],
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="space-y-1.5">
        <Label className="font-mono text-xs font-medium">linked_reports</Label>
        <Select
          value={selected ? String(selected.report_id) : ""}
          onValueChange={handleReport}
        >
          <SelectTrigger className="h-8 text-xs" aria-label="Report">
            <SelectValue placeholder="Choose a saved report..." />
          </SelectTrigger>
          <SelectContent>
            {options.map((report) => (
              <SelectItem
                key={report.report_id}
                value={String(report.report_id)}
              >
                {report.report_name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {!canRead ? (
          <p className="text-[11px] text-muted-foreground">
            You need reports:read to choose another report.
          </p>
        ) : null}
        {isError ? (
          <p className="text-[11px] text-destructive">
            The reports could not be loaded.
          </p>
        ) : null}
      </div>
      <CheckboxField
        id="generate-report-create-pdf"
        label="create_pdf"
        checked={values.create_pdf}
        onCheckedChange={(create_pdf) => patch({ create_pdf })}
      />
      <CheckboxField
        id="generate-report-create-csv"
        label="create_csv"
        checked={values.create_csv}
        onCheckedChange={(create_csv) => patch({ create_csv })}
        description="The data as CSV; a zip when the report has several sections."
      />
      <p className="text-[11px] text-muted-foreground">
        To email the files, connect a Send Mail step and switch on attach_files.
      </p>
    </div>
  );
}

export const GenerateReportPlugin: PluginUIComponent = {
  ConfigPanel: GenerateReportConfigPanel,
  HelpPanel: GenerateReportHelpPanel,
};
