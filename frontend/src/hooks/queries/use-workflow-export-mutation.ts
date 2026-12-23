"use client";

import { useCallback, useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { saveTextFile } from "@/lib/file-utils";
import type { CredentialListResponse } from "@/components/features/settings/credentials/types";
import type { Template } from "@/components/features/templates/types";
import type { ReportDefinition } from "@/components/features/reports/types/report-definition";
import {
  buildWorkflowExportReports,
  collectLinkedReports,
} from "@/components/features/workflows/utils/workflow-reports";
import type { ReferenceTarget } from "@/components/features/workflows/utils/workflow-import";
import type { WorkflowListResponse, WorkflowResponse } from "@/components/features/workflows/types/workflow-persistence";
import {
  WORKFLOW_EXPORT_FORMAT,
  type WorkflowExportFile,
} from "@/components/features/workflows/types/workflow-export";
import {
  buildCredentialExportReferences,
  buildGitRepositoryExportRefs,
  collectGitRepositoryIdsFromCanvas,
  buildWorkflowExportTemplates,
  collectCredentialReferencesFromCanvas,
  collectTemplateIdsFromCanvas,
  fillReferenceNames,
  namedReferenceKeysMissingName,
  slugifyWorkflowName,
} from "@/components/features/workflows/utils/workflow-export";

interface ExportDownload {
  fileName: string;
  content: string;
}

/** A finished export that leaves something out and waits for the user's yes. */
export interface PendingExport extends ExportDownload {
  problems: string[];
}

/** Lists of the objects an id in the canvas can point at, fetched only for the kinds that need a name. */
async function fetchReferenceTargets(
  apiCall: <T>(path: string, init?: RequestInit) => Promise<T>,
  configKeys: readonly string[],
): Promise<Record<string, ReferenceTarget[]>> {
  const result: Record<string, ReferenceTarget[]> = {};
  const wantsWorkflows = configKeys.some((k) => k === "workflow_id" || k === "deploy_workflow_id");
  if (wantsWorkflows) {
    const list = await apiCall<WorkflowListResponse>("workflows").catch(() => null);
    const targets = (list?.workflows ?? []).map((w) => ({ id: w.id, name: w.name }));
    result.workflow_id = targets;
    result.deploy_workflow_id = targets;
  }
  if (configKeys.includes("inventory_id")) {
    const list = await apiCall<{ inventories: ReferenceTarget[] }>("sources/nautobot").catch(() => null);
    result.inventory_id = (list?.inventories ?? []).map((i) => ({ id: i.id, name: i.name }));
  }
  if (configKeys.includes("connection_id")) {
    const list = await apiCall<{ connections: ReferenceTarget[] }>("secret-manager/connections").catch(
      () => null,
    );
    result.connection_id = (list?.connections ?? []).map((c) => ({ id: c.id, name: c.name }));
  }
  return result;
}

export function useWorkflowExportMutation() {
  const { apiCall } = useApi();
  const { toast } = useToast();
  const [pending, setPending] = useState<PendingExport | null>(null);

  const download = useCallback(
    (file: ExportDownload) => {
      saveTextFile(file.fileName, file.content, "application/json");
      toast({ title: "Export complete", description: "Workflow JSON was downloaded." });
    },
    [toast],
  );

  const mutation = useMutation({
    mutationFn: async (workflowId: number) => {
      const [wf, credentialsResponse] = await Promise.all([
        apiCall<WorkflowResponse>(`workflows/${workflowId}`),
        apiCall<CredentialListResponse>(
          "credentials?source=general&include_expired=true",
          { method: "GET" },
        ),
      ]);

      const rawCanvasNodes = wf.canvas_nodes ?? [];
      // Older canvases store an id without the name; the importer matches by name.
      const canvasNodes = fillReferenceNames(
        rawCanvasNodes,
        await fetchReferenceTargets(apiCall, namedReferenceKeysMissingName(rawCanvasNodes)),
      );
      const credentialNames = collectCredentialReferencesFromCanvas(canvasNodes);
      const credentialReferences = buildCredentialExportReferences(
        credentialNames,
        credentialsResponse.credentials ?? [],
      );

      // What cannot be read is collected, and the user decides whether to export without it.
      const problems: string[] = [];
      const linked = collectLinkedReports(canvasNodes);
      const readReports = await Promise.all(
        linked.map((link) =>
          apiCall<ReportDefinition>(`reports/definitions/${link.report_id}`).catch(
            (error: Error) => {
              problems.push(
                `Report "${link.report_name}" will be left out: ${error.message}`,
              );
              return null;
            },
          ),
        ),
      );
      const reports = readReports.filter((report): report is ReportDefinition => report !== null);

      const templateIds = [
        ...new Set([
          ...collectTemplateIdsFromCanvas(canvasNodes),
          ...reports.flatMap((r) => (r.template_id === null ? [] : [r.template_id])),
        ]),
      ];
      const failures = new Map<number, string>();
      const templates = (
        await Promise.all(
          templateIds.map((id) =>
            apiCall<Template>(`templates/${id}`).catch((error: Error) => {
              failures.set(id, error.message);
              return null;
            }),
          ),
        )
      ).filter((template): template is Template => template !== null);

      // A step's stale template id is simply left out; a report's template is worth asking about.
      const exportedReports = reports.map((report) => {
        const failure = report.template_id === null ? undefined : failures.get(report.template_id);
        if (failure === undefined) return report;
        problems.push(
          `Report "${report.name}" will be exported with the default template: ${failure}`,
        );
        return { ...report, template_id: null };
      });

      // Names of the git repositories the canvas points at, so an import can match them by name.
      const gitRepositoryIds = collectGitRepositoryIdsFromCanvas(canvasNodes);
      const gitRepositories =
        gitRepositoryIds.length === 0
          ? []
          : await apiCall<{ repositories: { id: number; name: string; category: string }[] }>(
              "git-repositories",
            )
              .then((response) => response.repositories ?? [])
              .catch(() => []);

      const envelope: WorkflowExportFile = {
        export_format: WORKFLOW_EXPORT_FORMAT,
        exported_at: new Date().toISOString(),
        name: wf.name,
        description: wf.description,
        folder: wf.folder,
        visibility: wf.visibility,
        notes: wf.notes ?? null,
        canvas_nodes: canvasNodes,
        canvas_edges: wf.canvas_edges ?? [],
        canvas_groups: wf.canvas_groups ?? [],
        static_attributes: wf.static_attributes ?? [],
        credential_references: credentialReferences,
        templates: buildWorkflowExportTemplates(templateIds, templates),
        git_repositories: buildGitRepositoryExportRefs(gitRepositoryIds, gitRepositories),
        reports: buildWorkflowExportReports(exportedReports),
      };

      const file: ExportDownload = {
        fileName: `${slugifyWorkflowName(wf.name)}.json`,
        content: JSON.stringify(envelope, null, 2),
      };
      return { ...file, problems };
    },
    onSuccess: ({ problems, ...file }) => {
      if (problems.length > 0) setPending({ ...file, problems });
      else download(file);
    },
    onError: (error: Error) => {
      toast({
        title: "Export failed",
        description: error.message,
        variant: "destructive",
      });
    },
  });

  const confirm = useCallback(() => {
    if (!pending) return;
    download(pending);
    setPending(null);
  }, [pending, download]);
  const cancel = useCallback(() => setPending(null), []);

  return { ...mutation, pending, confirm, cancel };
}
