"use client";

import { Button } from "@/components/ui/button";

import type { DeviceFunctionDraft } from "../hooks/use-device-function-draft";
import { FunctionSettings } from "./function-settings";

/** The Settings category of the Auto layout dialog. */
export function FunctionSettingsPane({
  draft,
  canEdit,
  loadError,
  saveError,
  isDirty,
  canSave,
  isSaving,
  change,
  save,
}: DeviceFunctionDraft) {
  if (loadError) {
    return (
      <p role="alert" className="p-5 text-sm text-destructive">
        {loadError.message}
      </p>
    );
  }
  if (!draft) {
    return <p className="p-5 text-sm text-muted-foreground">Loading…</p>;
  }

  return (
    <div className="flex min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <FunctionSettings draft={draft} disabled={!canEdit} onChange={change} />
      </div>
      <div className="flex shrink-0 items-center justify-end gap-3 border-t px-5 py-3">
        {saveError ? (
          <p role="alert" className="mr-auto text-sm text-destructive">
            {saveError.message}
          </p>
        ) : null}
        {canEdit ? null : (
          <p className="mr-auto text-xs text-muted-foreground">
            Changing these rules needs the right to write settings.
          </p>
        )}
        <Button disabled={!isDirty || !canSave || isSaving} onClick={save}>
          Save
        </Button>
      </div>
    </div>
  );
}
