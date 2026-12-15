"use client";

import { Pencil } from "lucide-react";
import { useCallback, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useToast } from "@/hooks/use-toast";
import {
  useGitFileContentQuery,
  useGitFileSaveMutation,
} from "@/hooks/queries/use-git-files-queries";

import { GitCodeEditor } from "../components/git-code-editor";
import type { GitFileSelection } from "../types/git-files";
import { monacoLanguageFor, resolveFocusLine, selectionLabel } from "../utils/git-files-utils";

interface FileViewDialogProps {
  repoId: number;
  /** The file (and version) to show; null closes the dialog. */
  target: GitFileSelection | null;
  /** The user holds git.files:write; editing is offered for the working-tree version only. */
  canEdit: boolean;
  onClose: () => void;
}

interface EditBodyProps {
  repoId: number;
  target: GitFileSelection;
  canEdit: boolean;
  onClose: () => void;
}

/** Mounted per file, so the edit state starts fresh each time a file is opened. */
function ViewBody({ repoId, target, canEdit, onClose }: EditBodyProps) {
  const { toast } = useToast();
  const { data, isLoading, error } = useGitFileContentQuery(repoId, target.path, target.ref);
  const save = useGitFileSaveMutation(repoId);
  // Edit mode is only ever entered with the Edit button (never inferred from an editor change).
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  // Text just saved, shown until the refetched content (which differs from `from`) arrives.
  const [saved, setSaved] = useState<{ text: string; from: string } | null>(null);
  const [message, setMessage] = useState("");
  // The line a search hit points at; the editor marks it when it mounts.
  const focusLine = useMemo(
    () => (data ? resolveFocusLine(data.content, target.focus) : null),
    [data, target.focus],
  );
  const editable = canEdit && target.ref === null && data !== undefined;
  const shownText =
    saved && data && data.content === saved.from ? saved.text : (data?.content ?? "");

  const handleSave = useCallback(() => {
    if (!editing || !data) return;
    save.mutate(
      {
        path: target.path,
        content: draft,
        message: message.trim(),
        baseCommit: data?.last_commit?.hash || null,
      },
      {
        onSuccess: (result) => {
          toast({
            title: result.commit_sha ? "Saved" : "No changes",
            description: result.commit_sha
              ? `Committed ${result.commit_sha.slice(0, 8)} and pushed.`
              : "The file content did not change.",
          });
          setSaved({ text: draft, from: data.content });
          setEditing(false);
          setMessage("");
        },
        onError: (err: Error) =>
          toast({
            title: "Save failed",
            description: err.message,
            variant: "destructive",
          }),
      },
    );
  }, [data, draft, editing, message, save, target.path, toast]);

  return (
    <>
      <DialogHeader className="px-6 pt-6">
        <DialogTitle className="font-mono text-base">{selectionLabel(target)}</DialogTitle>
        <DialogDescription>
          {target.ref ? "Read-only: an older version." : "Working tree of the configured branch."}
          {focusLine !== null ? ` Matching line ${focusLine} is marked.` : ""}
        </DialogDescription>
      </DialogHeader>
      <div className="min-h-0 flex-1 border-y">
        {isLoading ? <p className="p-6 text-sm text-muted-foreground">Loading…</p> : null}
        {error ? <p className="p-6 text-sm text-destructive">{error.message}</p> : null}
        {data ? (
          <GitCodeEditor
            value={editing ? draft : shownText}
            language={monacoLanguageFor(target.path)}
            readOnly={!editing}
            onChange={setDraft}
            highlightLine={focusLine}
          />
        ) : null}
      </div>
      <div className="flex items-center gap-2 px-6 py-3">
        {editing ? (
          <>
            <Input
              aria-label="Commit message"
              placeholder="Commit message"
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              className="flex-1"
            />
            <Button variant="outline" onClick={() => setEditing(false)} disabled={save.isPending}>
              Cancel
            </Button>
            <Button onClick={handleSave} disabled={!message.trim() || save.isPending}>
              {save.isPending ? "Saving…" : "Save (commit and push)"}
            </Button>
          </>
        ) : (
          <>
            <span className="flex-1" />
            {editable ? (
              <Button
                variant="outline"
                onClick={() => {
                  setDraft(shownText);
                  setEditing(true);
                }}
              >
                <Pencil className="mr-2 size-4" />
                Edit
              </Button>
            ) : null}
            <Button variant="secondary" onClick={onClose}>
              Close
            </Button>
          </>
        )}
      </div>
    </>
  );
}

export function FileViewDialog({ repoId, target, canEdit, onClose }: FileViewDialogProps) {
  return (
    <Dialog open={target !== null} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent className="flex h-[85vh] max-h-[85vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-5xl">
        {target ? (
          <ViewBody
            key={`${target.path}@${target.ref ?? ""}:${target.focus?.line ?? ""}`}
            repoId={repoId}
            target={target}
            canEdit={canEdit}
            onClose={onClose}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
