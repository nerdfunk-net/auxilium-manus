"use client";

import { useMemo, useState } from "react";

import {
  useDeviceFunctionsQuery,
  useSaveDeviceFunctions,
} from "@/hooks/queries/use-device-functions";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import type { DraftSettings } from "../types/device-functions";
import { fromDraft, isComplete, toDraft } from "../utils/device-functions";

/** The stored rules and what the user has changed of them, until it is saved. */
export function useDeviceFunctionDraft() {
  const user = useAuthStore((state) => state.user);
  const canEdit = hasPermission(user, "settings", "write");
  const stored = useDeviceFunctionsQuery();
  const { mutate, reset, error, isPending } = useSaveDeviceFunctions();
  const [edited, setEdited] = useState<DraftSettings | null>(null);

  const saved = useMemo(
    () => (stored.data ? toDraft(stored.data) : null),
    [stored.data],
  );
  const draft = edited ?? saved;
  const isDirty =
    edited !== null &&
    saved !== null &&
    JSON.stringify(fromDraft(edited)) !== JSON.stringify(fromDraft(saved));

  return {
    draft,
    canEdit,
    // A failed refresh leaves the rules already shown.
    loadError: stored.data ? null : stored.error,
    saveError: error,
    isDirty,
    canSave: draft !== null && isComplete(draft),
    isSaving: isPending,
    change: (next: DraftSettings) => {
      reset();
      setEdited(next);
    },
    save: () => {
      if (draft) {
        mutate(fromDraft(draft), { onSuccess: () => setEdited(null) });
      }
    },
  };
}

export type DeviceFunctionDraft = ReturnType<typeof useDeviceFunctionDraft>;
