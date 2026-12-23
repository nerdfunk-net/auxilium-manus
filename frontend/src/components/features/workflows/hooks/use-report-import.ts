"use client";

import { useMemo } from "react";

import { useReportDefinitionsQuery } from "@/hooks/queries/use-report-definitions-query";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import type { WorkflowExportFile } from "../types/workflow-export";
import {
  linkedReportsInFile,
  planReportImport,
  templatesNeededForImport,
  type ReportAccess,
} from "../utils/workflow-reports";

const EMPTY_DEFINITIONS: { id: number; name: string }[] = [];

/** What an import of these files does with their reports, and which embedded templates it needs. */
export function useReportImport(files: readonly WorkflowExportFile[]) {
  const user = useAuthStore((state) => state.user);
  const access = useMemo<ReportAccess>(
    () => ({
      canRead: hasPermission(user, "reports", "read"),
      canWrite: hasPermission(user, "reports", "write"),
    }),
    [user],
  );
  const hasReports = files.some((file) => linkedReportsInFile(file).length > 0);
  const query = useReportDefinitionsQuery({ enabled: hasReports && access.canRead });
  const definitions = query.data ?? EMPTY_DEFINITIONS;
  // Without the local list there is no telling which reports exist, so nothing may be promised.
  const loadFailed = hasReports && access.canRead && query.isError;

  return useMemo(() => {
    const linked = files.flatMap(linkedReportsInFile);
    const reports = [...new Map(linked.map((r) => [r.name, r])).values()];
    const plan = planReportImport(reports, definitions, access);
    const templates = files.flatMap((file) =>
      templatesNeededForImport(
        file.templates,
        file.canvas_nodes,
        file.reports,
        planReportImport(linkedReportsInFile(file), definitions, access).create,
      ),
    );
    return { access, plan, templates, isLoading: query.isLoading, loadFailed };
  }, [files, definitions, access, query.isLoading, loadFailed]);
}
