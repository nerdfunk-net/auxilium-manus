"use client";

import { useCallback, useMemo, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";

import { useTemplatesQuery } from "@/components/features/templates/hooks/use-templates-query";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { useWorkflowCheckNameMutation } from "@/hooks/queries/use-workflow-check-name";
import { useWorkflowMutations } from "@/hooks/queries/use-workflow-mutations";

import { summarizeTemplateImport } from "../utils/workflow-import-templates";
import { staticAttributeReferenceNodes } from "../utils/workflow-import-static-attributes";
import { collectChildRunInputReferences, collectNautobotIdReferences } from "../utils/workflow-import-nautobot-ids";
import { useReportImport } from "../hooks/use-report-import";
import { useWorkflowImportRemap } from "../hooks/use-workflow-import-remap";
import type { WorkflowExportFile } from "../types/workflow-export";
import { WorkflowImportCredentialRemap } from "./workflow-import-credential-remap";
import { WorkflowImportFileField } from "./workflow-import-file-field";
import { WorkflowImportFormFooter } from "./workflow-import-form-footer";
import { WorkflowImportMetadataFields } from "./workflow-import-metadata-fields";
import { WorkflowImportDatabaseIdRemap } from "./workflow-import-database-id-remap";
import { WorkflowImportNautobotIdWarning } from "./workflow-import-nautobot-id-warning";
import { WorkflowImportReportSummary } from "./workflow-import-report-summary";
import { WorkflowImportSourceRemap } from "./workflow-import-source-remap";
import { executeWorkflowImportSave } from "./workflow-import-save";
import {
  workflowImportSchema,
  type WorkflowImportFormValues,
} from "./workflow-import-schema";

type ImportFormValues = WorkflowImportFormValues;

interface WorkflowImportDialogProps {
  open: boolean;
  onClose: () => void;
}

const EMPTY_FILES: WorkflowExportFile[] = [];
const EMPTY_ID_LISTS: number[][] = [];
const EMPTY_CANVAS_NODES: Record<string, unknown>[] = [];
const EMPTY_CANVAS_NODES_LIST: Record<string, unknown>[][] = [];
const EMPTY_CREDENTIAL_REFS_LIST: WorkflowExportFile["credential_references"][] = [];

export function WorkflowImportDialog({
  open,
  onClose,
}: WorkflowImportDialogProps) {
  const { createWorkflow, updateWorkflow } = useWorkflowMutations();
  const checkName = useWorkflowCheckNameMutation();
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const { data: templatesData, isLoading: templatesLoading } = useTemplatesQuery({
    enabled: open,
  });

  const [importFile, setImportFile] = useState<WorkflowExportFile | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [pendingOverwrite, setPendingOverwrite] = useState<{
    message: string;
    existingId: number;
    values: ImportFormValues;
  } | null>(null);
  const [isChecking, setIsChecking] = useState(false);
  const [isResolvingTemplates, setIsResolvingTemplates] = useState(false);

  // The canvas plus stand-ins for the reference defaults of the run inputs, so both are asked alike.
  const canvasNodesList = useMemo(
    () =>
      importFile
        ? [[...importFile.canvas_nodes, ...staticAttributeReferenceNodes(importFile.static_attributes)]]
        : EMPTY_CANVAS_NODES_LIST,
    [importFile],
  );
  const nautobotIdReferences = useMemo(
    () => collectNautobotIdReferences(importFile?.canvas_nodes ?? EMPTY_CANVAS_NODES),
    [importFile],
  );
  const childRunInputs = useMemo(
    () => collectChildRunInputReferences(importFile?.canvas_nodes ?? EMPTY_CANVAS_NODES),
    [importFile],
  );
  const exportedTemplateIdsList = useMemo(
    () => (importFile ? [importFile.templates.map((template) => template.id)] : EMPTY_ID_LISTS),
    [importFile],
  );
  const credentialReferencesList = useMemo(
    () =>
      importFile ? [importFile.credential_references] : EMPTY_CREDENTIAL_REFS_LIST,
    [importFile],
  );

  const reportFiles = useMemo(() => (importFile ? [importFile] : EMPTY_FILES), [importFile]);
  const reportImport = useReportImport(reportFiles);

  const remap = useWorkflowImportRemap({
    canvasNodesList,
    credentialReferencesList,
    enabled: open && Boolean(importFile),
    gitRepositoryRefs: importFile?.git_repositories,
    exportedTemplateIdsList,
  });

  const {
    register,
    handleSubmit,
    setValue,
    control,
    reset,
    formState: { errors },
  } = useForm<ImportFormValues>({
    resolver: zodResolver(workflowImportSchema),
    defaultValues: {
      name: "",
      description: "",
      folder: "/",
      visibility: "private",
    },
  });

  const visibility = useWatch({ control, name: "visibility" });
  const isSaving =
    createWorkflow.isPending ||
    updateWorkflow.isPending ||
    isResolvingTemplates;

  const existingTemplates = useMemo(
    () => templatesData?.templates ?? [],
    [templatesData?.templates],
  );

  const templateImportSummary = useMemo(
    () =>
      !importFile || templatesLoading
        ? { reuse: [], create: [] }
        : summarizeTemplateImport(
            reportImport.templates.map((template) => template.name),
            existingTemplates.map((template) => template.name),
          ),
    [importFile, reportImport.templates, existingTemplates, templatesLoading],
  );

  const resetState = useCallback(() => {
    setImportFile(null);
    setParseError(null);
    setPendingOverwrite(null);
    setIsChecking(false);
    setIsResolvingTemplates(false);
    remap.resetRemapState();
    reset({ name: "", description: "", folder: "/", visibility: "private" });
  }, [reset, remap]);

  const handleClose = useCallback(() => {
    resetState();
    onClose();
  }, [resetState, onClose]);

  const handleFileParsed = useCallback(
    (parsed: WorkflowExportFile) => {
      setImportFile(parsed);
      setParseError(null);
      setPendingOverwrite(null);
      remap.resetRemapState();
      reset({
        name: parsed.name,
        description: parsed.description ?? "",
        folder: parsed.folder ?? "/",
        visibility: parsed.visibility,
      });
    },
    [reset, remap],
  );

  const handleFileError = useCallback(
    (message: string) => {
      setImportFile(null);
      remap.resetRemapState();
      setParseError(message);
    },
    [remap],
  );

  const performSave = useCallback(
    async (values: ImportFormValues, overwriteId?: number) => {
      if (!importFile) return;

      setIsResolvingTemplates(true);
      const warnings: string[] = [];
      try {
        const { credentialRemap, sourceRemaps, databaseIdRemaps } =
          remap.buildRemapArgs();
        await executeWorkflowImportSave({
          importFile,
          values,
          overwriteId,
          existingTemplates,
          templatesToCreateCount: templateImportSummary.create.length,
          credentialRemap,
          sourceRemaps,
          databaseIdRemaps,
          apiCall,
          queryClient,
          createWorkflow: createWorkflow.mutateAsync,
          updateWorkflow: updateWorkflow.mutateAsync,
          reportAccess: reportImport.access,
          onWarning: (warning) => warnings.push(warning),
        });

        toast({
          title: "Import complete",
          description: [`"${values.name}" was imported.`, ...warnings].join(" "),
        });
        handleClose();
      } catch (error) {
        toast({
          title: "Import failed",
          description:
            error instanceof Error
              ? error.message
              : "Could not import workflow.",
          variant: "destructive",
        });
      } finally {
        setIsResolvingTemplates(false);
      }
    },
    [
      importFile,
      existingTemplates,
      templateImportSummary.create.length,
      remap,
      reportImport.access,
      apiCall,
      queryClient,
      createWorkflow,
      updateWorkflow,
      toast,
      handleClose,
    ],
  );

  const onSubmit = useCallback(
    async (values: ImportFormValues) => {
      if (!remap.canProceed) {
        toast({
          title: remap.isCheckingReferences ? "Still checking references" : "References required",
          description: remap.isCheckingReferences
            ? "The referenced credentials, git repositories and sources are still being checked. Try again in a moment."
            : "Select a replacement for each referenced credential, git repository, or source before importing.",
          variant: "destructive",
        });
        return;
      }

      setPendingOverwrite(null);
      setIsChecking(true);
      try {
        const folder = values.folder || "/";
        const check = await checkName.mutateAsync({
          name: values.name,
          folder,
          visibility: values.visibility,
        });
        if (!check.available) {
          if (check.existing_id != null) {
            setPendingOverwrite({
              message:
                check.message ?? "A workflow with this name already exists.",
              existingId: check.existing_id,
              values,
            });
          }
          return;
        }
      } catch {
        // Ignore check errors and let the save attempt handle it
      } finally {
        setIsChecking(false);
      }
      await performSave(values);
    },
    [checkName, performSave, remap.canProceed, remap.isCheckingReferences, toast],
  );

  const showTemplateSummary =
    templateImportSummary.reuse.length + templateImportSummary.create.length > 0;

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && handleClose()}>
      <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Import Workflow</DialogTitle>
          <DialogDescription>
            Import a workflow from a previously exported JSON file.
          </DialogDescription>
        </DialogHeader>

        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex min-h-0 flex-1 flex-col"
        >
          <div className="flex-1 space-y-4 overflow-y-auto px-1 py-1">
            <WorkflowImportFileField
              importFile={importFile}
              parseError={parseError}
              onParsed={handleFileParsed}
              onError={handleFileError}
            />

            <WorkflowImportMetadataFields
              importFile={importFile}
              register={register}
              errors={errors}
              visibility={visibility}
              setValue={setValue}
              onClearPendingOverwrite={() => setPendingOverwrite(null)}
              pendingOverwrite={pendingOverwrite}
              onConfirmOverwrite={() =>
                pendingOverwrite &&
                void performSave(
                  pendingOverwrite.values,
                  pendingOverwrite.existingId,
                )
              }
              showTemplateSummary={showTemplateSummary}
              templateImportSummary={templateImportSummary}
            />

            {importFile && remap.credential.requirements.length > 0 ? (
              <WorkflowImportCredentialRemap
                requirements={remap.credential.requirements}
                credentials={remap.credential.credentials}
                value={remap.credential.value}
                onChange={remap.credential.onChange}
                isLoading={remap.credential.isLoading}
                loadFailed={remap.credential.loadFailed}
              />
            ) : null}

            {importFile ? <WorkflowImportReportSummary plan={reportImport.plan} loadFailed={reportImport.loadFailed} /> : null}

            {importFile ? <WorkflowImportDatabaseIdRemap databaseIds={remap.databaseIds} /> : null}

            {importFile ? <WorkflowImportNautobotIdWarning references={nautobotIdReferences} childRunInputs={childRunInputs} /> : null}

            {importFile ? (
              <WorkflowImportSourceRemap sources={remap.sources} subject="This workflow references" />
            ) : null}
          </div>

          <WorkflowImportFormFooter
            onClose={handleClose}
            disabled={
              !importFile ||
              isSaving ||
              isChecking ||
              templatesLoading ||
              reportImport.isLoading ||
              reportImport.loadFailed ||
              !remap.canProceed
            }
            submitLabel={
              isChecking
                ? "Checking…"
                : isResolvingTemplates
                  ? "Importing templates…"
                  : isSaving
                    ? "Importing…"
                    : "Import"
            }
          />
        </form>
      </DialogContent>
    </Dialog>
  );
}
