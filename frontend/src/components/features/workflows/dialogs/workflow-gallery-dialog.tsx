"use client";

import { useCallback, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { useTemplatesQuery } from "@/components/features/templates/hooks/use-templates-query";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { useWorkflowCheckNameMutation } from "@/hooks/queries/use-workflow-check-name";
import { useWorkflowGalleryListQuery } from "@/hooks/queries/use-workflow-gallery-query";
import { useWorkflowMutations } from "@/hooks/queries/use-workflow-mutations";

import {
  batchTargetId,
  countUnresolvedBatchLinks,
  describeGalleryResult,
  orderByBatchDependencies,
  type GalleryImportResult,
  resolveBatchTargets,
} from "../utils/workflow-import-batch";
import { staticAttributeReferenceNodes } from "../utils/workflow-import-static-attributes";
import { summarizeTemplateImport } from "../utils/workflow-import-templates";
import { WorkflowImportTemplateSummary } from "./workflow-import-template-summary";
import type { TemplateListResponse } from "@/components/features/templates/types";
import { collectChildRunInputReferences, collectNautobotIdReferences } from "../utils/workflow-import-nautobot-ids";
import { useReportImport } from "../hooks/use-report-import";
import { useWorkflowImportRemap } from "../hooks/use-workflow-import-remap";
import type { WorkflowExportFile } from "../types/workflow-export";
import { parseWorkflowExportFile } from "../utils/workflow-import";
import { WorkflowImportCredentialRemap } from "./workflow-import-credential-remap";
import { WorkflowImportDatabaseIdRemap } from "./workflow-import-database-id-remap";
import { WorkflowImportNautobotIdWarning } from "./workflow-import-nautobot-id-warning";
import { WorkflowImportReportSummary } from "./workflow-import-report-summary";
import { WorkflowImportSourceRemap } from "./workflow-import-source-remap";
import { executeWorkflowImportSave } from "./workflow-import-save";

const GALLERY_FOLDER = "Gallery";

interface WorkflowGalleryDialogProps {
  open: boolean;
  onClose: () => void;
}

type GalleryStep = "select" | "remap";

const EMPTY_CANVAS_NODES_LIST: Record<string, unknown>[][] = [];
const EMPTY_CREDENTIAL_REFS_LIST: WorkflowExportFile["credential_references"][] = [];
const EMPTY_NAMES: string[] = [];
const EMPTY_FILES: WorkflowExportFile[] = [];
const EMPTY_ID_LISTS: number[][] = [];
const EMPTY_GIT_REFS: WorkflowExportFile["git_repositories"] = [];

export function WorkflowGalleryDialog({ open, onClose }: WorkflowGalleryDialogProps) {
  const { data: listData, isLoading: listLoading } = useWorkflowGalleryListQuery({
    enabled: open,
  });
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { createWorkflow, updateWorkflow } = useWorkflowMutations();
  const checkName = useWorkflowCheckNameMutation();
  const { data: templatesData } = useTemplatesQuery({ enabled: open });

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [step, setStep] = useState<GalleryStep>("select");
  const [parsedFiles, setParsedFiles] = useState<WorkflowExportFile[] | null>(null);
  const [isFetchingFiles, setIsFetchingFiles] = useState(false);
  const [isImporting, setIsImporting] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(
    null,
  );

  const items = listData?.items ?? [];
  const existingTemplates = useMemo(
    () => templatesData?.templates ?? [],
    [templatesData?.templates],
  );

  // Each file's canvas plus stand-ins for the reference defaults of its run inputs.
  const canvasNodesList = useMemo(
    () =>
      parsedFiles?.map((file) => [
        ...file.canvas_nodes,
        ...staticAttributeReferenceNodes(file.static_attributes),
      ]) ?? EMPTY_CANVAS_NODES_LIST,
    [parsedFiles],
  );
  const credentialReferencesList = useMemo(
    () =>
      parsedFiles?.map((file) => file.credential_references) ??
      EMPTY_CREDENTIAL_REFS_LIST,
    [parsedFiles],
  );

  const gitRepositoryRefs = useMemo(
    () => parsedFiles?.flatMap((file) => file.git_repositories) ?? EMPTY_GIT_REFS,
    [parsedFiles],
  );
  // Per file: a template one file embeds is not asked for another file that only references it.
  const exportedTemplateIdsList = useMemo(
    () => parsedFiles?.map((file) => file.templates.map((t) => t.id)) ?? EMPTY_ID_LISTS,
    [parsedFiles],
  );
  const nautobotIdReferences = useMemo(
    () => collectNautobotIdReferences(canvasNodesList.flat()),
    [canvasNodesList],
  );
  const childRunInputs = useMemo(
    () => collectChildRunInputReferences(canvasNodesList.flat()),
    [canvasNodesList],
  );
  const reportImport = useReportImport(parsedFiles ?? EMPTY_FILES);
  const templateSummary = useMemo(
    () =>
      summarizeTemplateImport(
        reportImport.templates.map((t) => t.name),
        existingTemplates.map((t) => t.name),
      ),
    [reportImport.templates, existingTemplates],
  );
  const batchWorkflowNames = useMemo(
    () => parsedFiles?.map((file) => file.name) ?? EMPTY_NAMES,
    [parsedFiles],
  );

  const remap = useWorkflowImportRemap({
    canvasNodesList,
    credentialReferencesList,
    enabled: open && step === "remap",
    batchWorkflowNames,
    gitRepositoryRefs,
    exportedTemplateIdsList,
  });

  const toggleSelected = useCallback((id: string) => {
    setSelectedIds((previous) => {
      const next = new Set(previous);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }, []);

  const resetState = useCallback(() => {
    setSelectedIds(new Set());
    setStep("select");
    setParsedFiles(null);
    setIsFetchingFiles(false);
    setIsImporting(false);
    setProgress(null);
    remap.resetRemapState();
  }, [remap]);

  const handleClose = useCallback(() => {
    resetState();
    onClose();
  }, [resetState, onClose]);

  const handleProceedToRemap = useCallback(async () => {
    setIsFetchingFiles(true);
    try {
      const files = await Promise.all(
        [...selectedIds].map((id) =>
          apiCall<Record<string, unknown>>(`workflows/gallery/${id}`).then(
            (raw: Record<string, unknown>) => parseWorkflowExportFile(raw),
          ),
        ),
      );
      // A new selection starts with a clean mapping: earlier choices belong to another batch.
      remap.resetRemapState();
      setParsedFiles(files);
      setStep("remap");
    } catch (error) {
      toast({
        title: "Could not load gallery workflows",
        description: error instanceof Error ? error.message : "Unknown error.",
        variant: "destructive",
      });
    } finally {
      setIsFetchingFiles(false);
    }
  }, [selectedIds, apiCall, toast, remap]);

  const handleImport = useCallback(async () => {
    if (!parsedFiles || !remap.canProceed) return;

    setIsImporting(true);
    setProgress({ done: 0, total: parsedFiles.length });
    const result: GalleryImportResult = { imported: [], skipped: [], failed: [], clearedLinks: 0 };
    const warnings: string[] = [];

    try {
      const { credentialRemap, sourceRemaps, databaseIdRemaps } = remap.buildRemapArgs();

      // Workflows that point at each other (stage -> deploy) are created in dependency order, so the
      // id of the one created first can be written into the other.
      const createdIds = new Map<number, number>();

      for (const file of orderByBatchDependencies(parsedFiles, databaseIdRemaps)) {
        try {
          const check = await checkName.mutateAsync({
            name: file.name,
            folder: GALLERY_FOLDER,
            visibility: file.visibility,
          });
          if (!check.available) {
            result.skipped.push(file.name);
            continue;
          }

          // The list from before the batch started does not know the templates an earlier file created.
          const latestTemplates = await apiCall<TemplateListResponse>("templates")
            .then((response) => response.templates)
            .catch(() => existingTemplates);

          const created = await executeWorkflowImportSave({
            importFile: file,
            values: {
              name: file.name,
              description: file.description ?? "",
              folder: GALLERY_FOLDER,
              visibility: file.visibility,
            },
            existingTemplates: latestTemplates,
            templatesToCreateCount: file.templates.length,
            credentialRemap,
            sourceRemaps,
            databaseIdRemaps: resolveBatchTargets(databaseIdRemaps, createdIds),
            apiCall,
            queryClient,
            createWorkflow: createWorkflow.mutateAsync,
            updateWorkflow: updateWorkflow.mutateAsync,
            reportAccess: reportImport.access,
            onWarning: (warning) => warnings.push(`${file.name}: ${warning}`),
          });
          result.clearedLinks += countUnresolvedBatchLinks(file, databaseIdRemaps, createdIds);
          createdIds.set(batchTargetId(parsedFiles.indexOf(file)), created.id);
          result.imported.push(file.name);
        } catch (error) {
          result.failed.push({
            name: file.name,
            message: error instanceof Error ? error.message : "unknown error",
          });
        } finally {
          setProgress((previous) =>
            previous ? { ...previous, done: previous.done + 1 } : previous,
          );
        }
      }

      toast({
        title: result.failed.length > 0 ? "Gallery import finished with errors" : "Gallery import finished",
        description: describeGalleryResult({ ...result, warnings }),
        variant: result.failed.length > 0 ? "destructive" : "default",
      });
      handleClose();
    } finally {
      setIsImporting(false);
      setProgress(null);
    }
  }, [
    parsedFiles,
    remap,
    reportImport.access,
    checkName,
    existingTemplates,
    apiCall,
    queryClient,
    createWorkflow,
    updateWorkflow,
    toast,
    handleClose,
  ]);

  return (
    <Dialog open={open} onOpenChange={(isOpen: boolean) => !isOpen && handleClose()}>
      <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Workflow Gallery</DialogTitle>
          <DialogDescription>
            {step === "select"
              ? 'Select one or more example workflows to import into the "Gallery" folder.'
              : "Ids and names in the selected workflows come from another system. Confirm what each reference should point to here before importing."}
          </DialogDescription>
        </DialogHeader>

        {step === "select" ? (
          <>
            <div className="flex-1 space-y-2 overflow-y-auto px-1 py-1">
              {listLoading ? (
                <p className="text-sm text-muted-foreground">Loading…</p>
              ) : items.length === 0 ? (
                <p className="text-sm italic text-muted-foreground">
                  No example workflows available.
                </p>
              ) : (
                items.map((item) => (
                  <div
                    key={item.id}
                    onClick={() => toggleSelected(item.id)}
                    role="presentation" // the checkbox inside is the keyboard control
                    className="flex w-full cursor-pointer items-start gap-3 rounded-md border p-3 text-left hover:bg-muted/50"
                  >
                    <span role="presentation" onClick={(e) => e.stopPropagation()}>
                      <Checkbox
                        className="mt-0.5"
                        checked={selectedIds.has(item.id)}
                        onCheckedChange={() => toggleSelected(item.id)}
                      />
                    </span>
                    <span className="grid gap-0.5">
                      <span className="text-sm font-medium">{item.name}</span>
                      {item.description ? (
                        <span className="text-xs text-muted-foreground">
                          {item.description}
                        </span>
                      ) : null}
                    </span>
                  </div>
                ))
              )}
            </div>
            <DialogFooter className="shrink-0 pt-4">
              <Button type="button" variant="outline" onClick={handleClose}>
                Cancel
              </Button>
              <Button
                type="button"
                disabled={selectedIds.size === 0 || isFetchingFiles}
                onClick={() => void handleProceedToRemap()}
              >
                {isFetchingFiles ? "Loading…" : `Import Selected (${selectedIds.size})`}
              </Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <div className="flex-1 space-y-4 overflow-y-auto px-1 py-1">
              <p className="text-xs text-muted-foreground">
                Importing: {parsedFiles?.map((file) => file.name).join(", ")}
              </p>

              {remap.credential.requirements.length > 0 ? (
                <WorkflowImportCredentialRemap
                  requirements={remap.credential.requirements}
                  credentials={remap.credential.credentials}
                  value={remap.credential.value}
                  onChange={remap.credential.onChange}
                  isLoading={remap.credential.isLoading}
                  loadFailed={remap.credential.loadFailed}
                />
              ) : null}

              <WorkflowImportReportSummary plan={reportImport.plan} loadFailed={reportImport.loadFailed} />

              <WorkflowImportDatabaseIdRemap databaseIds={remap.databaseIds} />

              <WorkflowImportSourceRemap sources={remap.sources} subject="These workflows reference" />

              <WorkflowImportNautobotIdWarning references={nautobotIdReferences} childRunInputs={childRunInputs} />

              {templateSummary.reuse.length + templateSummary.create.length > 0 ? (
                <WorkflowImportTemplateSummary summary={templateSummary} />
              ) : null}
            </div>
            <DialogFooter className="shrink-0 pt-4">
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  remap.resetRemapState();
                  setStep("select");
                }}
                disabled={isImporting}
              >
                Back
              </Button>
              <Button
                type="button"
                disabled={isImporting || !remap.canProceed || reportImport.isLoading || reportImport.loadFailed}
                onClick={() => void handleImport()}
              >
                {isImporting
                  ? `Importing (${progress?.done ?? 0}/${progress?.total ?? 0})…`
                  : "Import"}
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
