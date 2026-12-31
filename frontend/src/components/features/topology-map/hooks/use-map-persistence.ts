"use client";

import { useCallback, useMemo, useState } from "react";

import type { SaveAsValues } from "@/components/shared/saved-items/types";
import { useTopologyMapApi } from "@/hooks/queries/use-topology-maps";
import { isConflictError } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission, hasRole } from "@/lib/permissions";

import { isDirty, useTopologyMapStore } from "../stores/topology-map-store";
import { toContent } from "../utils/saved-map";

export type MapDialog =
  | "open"
  | "manage"
  | "save-as"
  | "conflict"
  | "discard-for-new"
  | "discard-for-open";

/** New, open, save and save as, and which dialog that needs. */
export function useMapPersistence() {
  const api = useTopologyMapApi();
  const { toast } = useToast();
  const user = useAuthStore((state) => state.user);
  const [dialog, setDialog] = useState<MapDialog | null>(null);
  const savedMap = useTopologyMapStore((state) => state.savedMap);
  const loadMap = useTopologyMapStore((state) => state.loadMap);
  const newMap = useTopologyMapStore((state) => state.newMap);

  const canWrite = hasPermission(user, "topology_maps", "write");
  const canDelete = hasPermission(user, "topology_maps", "delete");
  const userId = user?.id;
  const isAdmin = hasRole(user, "admin");
  /** As on the server: the creator, or an administrator. */
  const mayManage = useCallback(
    (creatorId: number | null) => isAdmin || creatorId === userId,
    [isAdmin, userId],
  );

  const fail = useCallback(
    (title: string, error: unknown) =>
      toast({
        title,
        description: error instanceof Error ? error.message : "",
        variant: "destructive",
      }),
    [toast],
  );

  /** Sends the map as it is now; the store learns of it unless another map took its place. */
  const send = useCallback(
    async (
      existing: number | null,
      values: Partial<SaveAsValues>,
      expected?: string,
    ) => {
      const state = useTopologyMapStore.getState();
      const content = toContent(state);
      const saved =
        existing === null
          ? await api.create({ ...(values as SaveAsValues), content })
          : await api.update({
              id: existing,
              data: { ...values, content, expected_updated_at: expected },
            });
      const now = useTopologyMapStore.getState();
      if (now.generation === state.generation) {
        now.markSaved(saved, JSON.stringify(content));
      }
      toast({ title: "Saved", description: saved.name });
    },
    [api, toast],
  );

  const save = useCallback(
    async (overwrite = false) => {
      const current = useTopologyMapStore.getState().savedMap;
      // Someone else's map can only be saved as one's own.
      if (!current || !mayManage(current.creatorId)) {
        setDialog("save-as");
        return;
      }
      setDialog(null);
      try {
        await send(current.id, {}, overwrite ? undefined : current.updatedAt);
      } catch (error) {
        if (isConflictError(error)) setDialog("conflict");
        else fail("The map was not saved", error);
      }
    },
    [fail, mayManage, send],
  );

  const saveAs = useCallback(
    async (values: SaveAsValues, existingId: number | null = null) => {
      try {
        await send(existingId, values);
        setDialog(null);
      } catch (error) {
        fail("The map was not saved", error);
      }
    },
    [fail, send],
  );

  const open = useCallback(
    async (id: number) => {
      setDialog(null);
      try {
        loadMap(await api.load(id));
      } catch (error) {
        fail("The map was not opened", error);
      }
    },
    [api, fail, loadMap],
  );

  const requestNew = useCallback(() => {
    if (isDirty(useTopologyMapStore.getState())) setDialog("discard-for-new");
    else newMap();
  }, [newMap]);

  const confirmNew = useCallback(() => {
    setDialog(null);
    newMap();
  }, [newMap]);

  const requestOpen = useCallback(
    () =>
      setDialog(
        isDirty(useTopologyMapStore.getState()) ? "discard-for-open" : "open",
      ),
    [],
  );

  return useMemo(
    () => ({
      dialog,
      setDialog,
      savedMap,
      canWrite,
      canDelete,
      mayManage,
      isSaving: api.isSaving,
      checkName: api.checkName,
      save,
      saveAs,
      open,
      requestNew,
      confirmNew,
      requestOpen,
    }),
    [
      dialog,
      savedMap,
      canWrite,
      canDelete,
      mayManage,
      api.isSaving,
      api.checkName,
      save,
      saveAs,
      open,
      requestNew,
      confirmNew,
      requestOpen,
    ],
  );
}

export type MapPersistence = ReturnType<typeof useMapPersistence>;
