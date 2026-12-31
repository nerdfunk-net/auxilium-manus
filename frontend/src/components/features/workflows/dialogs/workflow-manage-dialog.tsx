"use client";

import { useCallback, useMemo, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { LibraryBig, Upload } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { useWorkflowExportMutation } from "@/hooks/queries/use-workflow-export-mutation";
import { useWorkflowMutations } from "@/hooks/queries/use-workflow-mutations";
import { useWorkflowsQuery } from "@/hooks/queries/use-workflows-query";
import { useToast } from "@/hooks/use-toast";
import { queryKeys } from "@/lib/query-keys";

import { useWorkflowGitRepositories } from "../hooks/use-workflow-git-repositories";
import { FolderSidebar } from "@/components/shared/saved-items/folder-sidebar";
import type {
  WorkflowListResponse,
  WorkflowSummary,
  WorkflowVisibility,
} from "../types/workflow-persistence";
import {
  buildFolderCounts,
  getFolderLabel,
  getSortedFolders,
  normalizeFolder,
} from "@/components/shared/saved-items/folders";
import { WorkflowExportConfirmDialog } from "./workflow-export-confirm-dialog";
import { WorkflowGalleryDialog } from "./workflow-gallery-dialog";
import { WorkflowImportDialog } from "./workflow-import-dialog";
import { WorkflowManageFilters } from "./workflow-manage-filters";

const editSchema = z.object({
  name: z.string().min(1, "Name is required").max(255),
  description: z.string().max(2000).optional(),
  folder: z.string().max(500).optional(),
  visibility: z.enum(["public", "private"]),
  is_version_controlled: z.boolean(),
});

type EditFormValues = z.infer<typeof editSchema>;

interface WorkflowManageDialogProps {
  open: boolean;
  onClose: () => void;
}

const NO_PROBLEMS: string[] = [];

export function WorkflowManageDialog({
  open,
  onClose,
}: WorkflowManageDialogProps) {
  const { data, isLoading, error } = useWorkflowsQuery();
  const { updateWorkflow, deleteWorkflow } = useWorkflowMutations();
  // `useMutation` returns a new object on every state change; its `mutate` is stable.
  const { mutate: updateWorkflowMutate } = updateWorkflow;
  const { mutate: deleteWorkflowMutate } = deleteWorkflow;
  const { toast } = useToast();
  const exportWorkflow = useWorkflowExportMutation();
  const queryClient = useQueryClient();
  const { hasConfiguredGitRepository } = useWorkflowGitRepositories();

  const workflows = useMemo(() => data?.workflows ?? [], [data]);

  const folderCounts = useMemo(() => buildFolderCounts(workflows), [workflows]);
  const sortedFolders = useMemo(
    () => getSortedFolders(folderCounts),
    [folderCounts],
  );

  const [selectedFolder, setSelectedFolder] = useState<string | null>(null);
  const [editingWorkflow, setEditingWorkflow] =
    useState<WorkflowSummary | null>(null);
  const [deletingWorkflowId, setDeletingWorkflowId] = useState<number | null>(
    null,
  );
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [isImportOpen, setIsImportOpen] = useState(false);
  const [isGalleryOpen, setIsGalleryOpen] = useState(false);

  const filteredWorkflows = useMemo(() => {
    if (selectedFolder === null) return workflows;
    return workflows.filter(
      (wf) => normalizeFolder(wf.folder) === selectedFolder,
    );
  }, [workflows, selectedFolder]);

  const {
    register,
    handleSubmit,
    setValue,
    control,
    reset,
    formState: { errors },
  } = useForm<EditFormValues>({
    resolver: zodResolver(editSchema),
  });

  const visibility = useWatch({ control, name: "visibility" });

  const handleEditClick = useCallback(
    (wf: WorkflowSummary) => {
      setSaveError(null);
      setSaveSuccess(null);
      setDeletingWorkflowId(null);
      setEditingWorkflow(wf);
      reset({
        name: wf.name,
        description: wf.description ?? "",
        folder: wf.folder ?? "/",
        visibility: wf.visibility,
        is_version_controlled: wf.is_version_controlled,
      });
    },
    [reset],
  );

  const handleCancelEdit = useCallback(() => {
    setEditingWorkflow(null);
    setSaveError(null);
    setSaveSuccess(null);
    reset();
  }, [reset]);

  const handleSaveEdit = useCallback(
    (values: EditFormValues) => {
      if (!editingWorkflow) return;
      setSaveError(null);
      setSaveSuccess(null);
      updateWorkflowMutate(
        // An empty folder means the root; the server stores what it is sent.
        { id: editingWorkflow.id, data: { ...values, folder: values.folder || "/" } },
        {
          onSuccess: (updated) => {
            // Patch the cached list immediately so the folder tree re-derives
            // without waiting for the background refetch to complete.
            queryClient.setQueryData(
              queryKeys.workflows.list(),
              (old: WorkflowListResponse | undefined) => {
                if (!old) return old;
                return {
                  ...old,
                  workflows: old.workflows.map((wf) =>
                    wf.id === updated.id
                      ? {
                          ...wf,
                          name: updated.name,
                          description: updated.description,
                          folder: updated.folder,
                          visibility: updated.visibility,
                          is_version_controlled: updated.is_version_controlled,
                          updated_at: updated.updated_at,
                        }
                      : wf,
                  ),
                };
              },
            );
            setSaveSuccess(`"${updated.name}" saved.`);
            setEditingWorkflow(null);
          },
          onError: (error) =>
            setSaveError(error.message || "Failed to update workflow."),
        },
      );
    },
    [editingWorkflow, updateWorkflowMutate, queryClient],
  );

  const handleDeleteConfirm = useCallback(() => {
    if (deletingWorkflowId === null) return;
    deleteWorkflowMutate(deletingWorkflowId, {
      onSuccess: () => {
        if (editingWorkflow?.id === deletingWorkflowId) {
          setEditingWorkflow(null);
          reset();
        }
        setDeletingWorkflowId(null);
      },
      onError: (error) => {
        setDeletingWorkflowId(null);
        // For example "The workflow has runs in progress": without this the dialog just
        // closes the confirmation and the workflow stays, with no word why.
        toast({
          title: "Delete failed",
          description: error.message || "The workflow could not be deleted.",
          variant: "destructive",
        });
      },
    });
  }, [deletingWorkflowId, deleteWorkflowMutate, editingWorkflow, reset, toast]);

  const handleDeleteRequest = useCallback(
    (wf: WorkflowSummary) => {
      setDeletingWorkflowId(wf.id);
      if (editingWorkflow?.id === wf.id) {
        setEditingWorkflow(null);
        reset();
      }
    },
    [editingWorkflow, reset],
  );

  const selectedFolderLabel =
    selectedFolder === null
      ? "ALL"
      : getFolderLabel(selectedFolder).toUpperCase();

  return (
    <>
      <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
        <DialogContent className="flex h-[88vh] max-h-[88vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-4xl">
          <DialogHeader className="border-b px-6 py-4">
            <DialogTitle>Manage Workflows</DialogTitle>
            <DialogDescription>
              View, rename, and delete your saved workflows.
            </DialogDescription>
          </DialogHeader>

          <div className="flex min-h-0 flex-1 overflow-hidden">
            <FolderSidebar
              totalCount={workflows.length}
              folderCounts={folderCounts}
              sortedFolders={sortedFolders}
              selectedFolder={selectedFolder}
              onSelectFolder={setSelectedFolder}
            />

            <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <WorkflowManageFilters
                selectedFolderLabel={selectedFolderLabel}
                isLoading={isLoading}
                error={error}
                filteredWorkflows={filteredWorkflows}
                deletingWorkflowId={deletingWorkflowId}
                editingWorkflowId={editingWorkflow?.id}
                isDeletePending={deleteWorkflow.isPending}
                isExportPending={exportWorkflow.isPending}
                exportingWorkflowId={
                  exportWorkflow.isPending
                    ? (exportWorkflow.variables as number | undefined)
                    : undefined
                }
                onDeleteConfirm={handleDeleteConfirm}
                onDeleteCancel={() => setDeletingWorkflowId(null)}
                onEdit={handleEditClick}
                onExport={(wf) => exportWorkflow.mutate(wf.id)}
                onDelete={handleDeleteRequest}
              />

              <div className="border-t bg-muted/20 p-4">
                <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  General
                </p>

                {editingWorkflow ? (
                  <form
                    onSubmit={handleSubmit(handleSaveEdit)}
                    className="grid grid-cols-2 gap-3"
                  >
                    <div className="grid gap-1">
                      <Label className="text-xs" htmlFor="edit-name">
                        Name
                      </Label>
                      <Input
                        id="edit-name"
                        className="h-8 text-sm"
                        {...register("name")}
                      />
                      {errors.name ? (
                        <p className="text-xs text-destructive">
                          {errors.name.message}
                        </p>
                      ) : null}
                    </div>

                    <div className="grid gap-1">
                      <Label className="text-xs" htmlFor="edit-folder">
                        Folder
                      </Label>
                      <Input
                        id="edit-folder"
                        className="h-8 text-sm"
                        placeholder="/"
                        {...register("folder")}
                      />
                    </div>

                    <div className="grid gap-1">
                      <Label className="text-xs" htmlFor="edit-description">
                        Description
                      </Label>
                      <Input
                        id="edit-description"
                        className="h-8 text-sm"
                        placeholder="Optional"
                        {...register("description")}
                      />
                    </div>

                    <div className="grid gap-1">
                      <Label className="text-xs" htmlFor="edit-visibility">
                        Visibility
                      </Label>
                      <Select
                        value={visibility}
                        onValueChange={(v) =>
                          setValue("visibility", v as WorkflowVisibility)
                        }
                      >
                        <SelectTrigger
                          id="edit-visibility"
                          className="h-8 text-sm"
                        >
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="private">Private</SelectItem>
                          <SelectItem value="public">Public</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="col-span-2 flex items-center justify-between rounded-lg border px-3 py-2">
                      <div>
                        <Label className="mb-0 text-xs" htmlFor="edit-version-controlled">
                          Version controlled
                        </Label>
                        <p className="text-xs text-muted-foreground">
                          {hasConfiguredGitRepository
                            ? "Every save is also committed to the configured Git repository."
                            : "Configure a Git repository in Settings → Git Repositories first."}
                        </p>
                      </div>
                      <Controller
                        control={control}
                        name="is_version_controlled"
                        render={({ field }) => (
                          <Switch
                            id="edit-version-controlled"
                            checked={field.value}
                            disabled={!hasConfiguredGitRepository && !field.value}
                            onCheckedChange={field.onChange}
                          />
                        )}
                      />
                    </div>

                    {saveError ? (
                      <p className="col-span-2 text-xs text-destructive">
                        {saveError}
                      </p>
                    ) : null}

                    <div className="col-span-2 flex items-center justify-between">
                      <p className="text-xs text-muted-foreground">
                        Editing:{" "}
                        <span className="font-medium text-foreground">
                          {editingWorkflow.name}
                        </span>
                      </p>
                      <div className="flex gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={handleCancelEdit}
                        >
                          Cancel
                        </Button>
                        <Button
                          type="submit"
                          size="sm"
                          disabled={updateWorkflow.isPending}
                        >
                          {updateWorkflow.isPending
                            ? "Saving…"
                            : "Save changes"}
                        </Button>
                      </div>
                    </div>
                  </form>
                ) : (
                  <p className="text-sm italic text-muted-foreground">
                    {saveSuccess ?? "Select a workflow to edit its details."}
                  </p>
                )}
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between border-t px-6 py-4">
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => setIsGalleryOpen(true)}>
                <LibraryBig className="mr-2 size-4" />
                Gallery
              </Button>
              <Button variant="outline" onClick={() => setIsImportOpen(true)}>
                <Upload className="mr-2 size-4" />
                Import…
              </Button>
            </div>
            <Button variant="outline" onClick={onClose}>
              Close
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <WorkflowImportDialog
        open={isImportOpen}
        onClose={() => setIsImportOpen(false)}
      />
      <WorkflowGalleryDialog
        open={isGalleryOpen}
        onClose={() => setIsGalleryOpen(false)}
      />
      <WorkflowExportConfirmDialog
        problems={exportWorkflow.pending?.problems ?? NO_PROBLEMS}
        onConfirm={exportWorkflow.confirm}
        onCancel={exportWorkflow.cancel}
      />
    </>
  );
}
