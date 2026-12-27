"use client";

import { Loader2, Pencil } from "lucide-react";
import { useCallback, useMemo, useState } from "react";

import type { WidgetComponentProps } from "@/components/features/dashboard/types/dashboard";
import {
  parsePresentation,
  presentationOptions,
  parseReportDataSettings,
} from "@/components/features/dashboard/widgets/report-data-utils";
import { SectionQueryDialog } from "@/components/features/reports/components/section-query-dialog";
import { SectionResult } from "@/components/features/reports/components/section-result";
import {
  PRESENTATION_LABELS,
  type Presentation,
} from "@/components/features/reports/types/report-definition";
import type { ReportQuerySpec } from "@/components/features/reports/types/report-query";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useDashboardReportDataQuery } from "@/hooks/queries/use-dashboard-report-data-query";

const PRESENTATION_OPTIONS = Object.keys(PRESENTATION_LABELS) as Presentation[];

export function ReportDataWidget({
  settings,
  onSettingsChange,
}: WidgetComponentProps) {
  const { query, presentation } = useMemo(
    () => parseReportDataSettings(settings),
    [settings],
  );
  const [dialogOpen, setDialogOpen] = useState(false);
  const { data, isLoading, error } = useDashboardReportDataQuery(query);

  const handleSaveQuery = useCallback(
    // Drop a saved presentation: the new query may not fit it, so it is derived again.
    (next: ReportQuerySpec) =>
      onSettingsChange?.({ query: next, presentation: undefined }),
    [onSettingsChange],
  );

  const handlePresentationChange = useCallback(
    (value: string) => {
      const next = parsePresentation(value);
      if (next) onSettingsChange?.({ presentation: next });
    },
    [onSettingsChange],
  );

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex shrink-0 items-center justify-between gap-2">
        <p className="min-w-0 truncate text-xs text-muted-foreground">
          {query ? `${query.dataset} · ${query.scope.kind}` : "Not configured"}
        </p>
        <div className="flex shrink-0 items-center gap-1">
          {query ? (
            <Select
              onValueChange={handlePresentationChange}
              value={presentation}
            >
              <SelectTrigger
                aria-label="Presentation"
                className="h-7 w-32 text-xs"
              >
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {presentationOptions(query, PRESENTATION_OPTIONS).map((option) => (
                  <SelectItem key={option} value={option}>
                    {PRESENTATION_LABELS[option]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : null}
          {query ? (
            <Button
              aria-label="Edit query"
              className="size-7"
              onClick={() => setDialogOpen(true)}
              size="icon"
              variant="ghost"
            >
              <Pencil className="size-4" />
            </Button>
          ) : null}
        </div>
      </div>

      {!query ? (
        <div className="flex flex-1 flex-col items-start gap-2">
          <p className="text-sm text-muted-foreground">
            Show data that a Store for Report step collected: count devices per
            value, a sum or average, a trend over time, or a table.
          </p>
          <Button
            onClick={() => setDialogOpen(true)}
            size="sm"
            variant="outline"
          >
            Set up query
          </Button>
        </div>
      ) : isLoading ? (
        <div className="flex flex-1 items-center justify-center text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : error ? (
        <p className="min-h-0 flex-1 overflow-auto break-words text-sm text-destructive">
          Failed to load report data: {error.message}
        </p>
      ) : data ? (
        <>
          <div
            className={
              presentation === "bar" || presentation === "line"
                ? "min-h-0 flex-1 overflow-hidden"
                : "min-h-0 flex-1 overflow-auto"
            }
          >
            {data.rows.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                The query matched no data.
              </p>
            ) : (
              <SectionResult fill presentation={presentation} result={data} />
            )}
          </div>
          {data.truncated ? (
            <p className="shrink-0 text-xs text-muted-foreground">
              Partial: more rows matched than the query limit; only the first rows in the query&apos;s order are shown.
            </p>
          ) : null}
        </>
      ) : null}

      <SectionQueryDialog
        onOpenChange={setDialogOpen}
        onSave={handleSaveQuery}
        open={dialogOpen}
        query={query ?? undefined}
      />
    </div>
  );
}
