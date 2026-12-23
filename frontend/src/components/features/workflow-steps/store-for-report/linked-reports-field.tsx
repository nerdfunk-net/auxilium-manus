"use client";

import { useCallback, useMemo } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { useReportDefinitionsQuery } from "@/hooks/queries/use-report-definitions-query";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import type { LinkedReport } from "./config";

interface LinkedReportsFieldProps {
  dataset: string;
  value: LinkedReport[];
  onChange: (next: LinkedReport[]) => void;
}

interface Option extends LinkedReport {
  usesDataset: boolean;
  missing: boolean;
}

/** Which reports are exported together with the workflow. */
export function LinkedReportsField({ dataset, value, onChange }: LinkedReportsFieldProps) {
  const user = useAuthStore((state) => state.user);
  const canRead = hasPermission(user, "reports", "read");
  const { data, isLoading, isError } = useReportDefinitionsQuery({ enabled: canRead });

  const options = useMemo<Option[]>(() => {
    const known = (data ?? []).map((report) => ({
      report_id: report.id,
      report_name: report.name,
      usesDataset: report.datasets.includes(dataset.trim()),
      missing: false,
    }));
    const ids = new Set(known.map((option) => option.report_id));
    const unknown = value
      .filter((link) => !ids.has(link.report_id))
      .map((link) => ({ ...link, usesDataset: false, missing: data !== undefined }));
    return [...unknown, ...known].sort((a, b) => Number(b.usesDataset) - Number(a.usesDataset));
  }, [data, dataset, value]);

  const toggle = useCallback(
    (option: Option) => {
      const linked = value.some((link) => link.report_id === option.report_id);
      onChange(
        linked
          ? value.filter((link) => link.report_id !== option.report_id)
          : [...value, { report_id: option.report_id, report_name: option.report_name }],
      );
    },
    [value, onChange],
  );

  return (
    <div className="space-y-1.5">
      <p className="text-xs font-medium">Export reports with workflow</p>
      {!canRead ? (
        <p className="text-[11px] text-muted-foreground">
          {value.length > 0 ? `Linked: ${value.map((link) => link.report_name).join(", ")}. ` : ""}
          You need reports:read to change the linked reports.
        </p>
      ) : (
        <>
          {isLoading ? <p className="text-[11px] text-muted-foreground">Loading reports…</p> : null}
          {isError ? (
            <p className="text-[11px] text-destructive">The reports could not be loaded.</p>
          ) : null}
          {data && options.length === 0 ? (
            <p className="text-[11px] text-muted-foreground">No saved reports yet.</p>
          ) : null}
          <div className="max-h-40 space-y-1 overflow-y-auto">
            {options.map((option) => (
              <label key={option.report_id} className="flex items-center gap-2 text-xs">
                <Checkbox
                  checked={value.some((link) => link.report_id === option.report_id)}
                  onCheckedChange={() => toggle(option)}
                />
                <span>{option.report_name}</span>
                {option.usesDataset ? (
                  <span className="text-[11px] text-muted-foreground">uses this dataset</span>
                ) : null}
                {option.missing ? (
                  <span className="text-[11px] text-destructive">no longer exists</span>
                ) : null}
              </label>
            ))}
          </div>
        </>
      )}
      <p className="text-[11px] text-muted-foreground">
        A linked report and its template are part of the workflow export. Collected data,
        snapshots and e-mail recipients are not.
      </p>
    </div>
  );
}
