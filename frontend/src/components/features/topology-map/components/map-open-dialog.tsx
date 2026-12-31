"use client";

import { Pencil, Trash2 } from "lucide-react";
import { useCallback, useState } from "react";

import { DiscardDialog } from "@/components/shared/saved-items/discard-dialog";
import { OpenDialog } from "@/components/shared/saved-items/open-dialog";
import { SaveAsDialog } from "@/components/shared/saved-items/save-as-dialog";
import type { SaveAsValues } from "@/components/shared/saved-items/types";
import { Button } from "@/components/ui/button";
import {
  useTopologyMapApi,
  useTopologyMapsQuery,
} from "@/hooks/queries/use-topology-maps";
import { useToast } from "@/hooks/use-toast";

import type { MapPersistence } from "../hooks/use-map-persistence";
import { useTopologyMapStore } from "../stores/topology-map-store";
import type { TopologyMapSummary } from "../types/saved-map";

const NO_MAPS: TopologyMapSummary[] = [];

interface MapOpenDialogProps {
  persistence: MapPersistence;
  /** Rename, move and delete instead of open. */
  manage: boolean;
}

/** The saved maps: to open one, or to manage them. */
export function MapOpenDialog({ persistence, manage }: MapOpenDialogProps) {
  const { data, isLoading, error } = useTopologyMapsQuery();
  const api = useTopologyMapApi();
  const { toast } = useToast();
  const [editing, setEditing] = useState<TopologyMapSummary | null>(null);
  const [deleting, setDeleting] = useState<TopologyMapSummary | null>(null);
  const { canWrite, canDelete, mayManage, open, setDialog } = persistence;

  const fail = useCallback(
    (title: string, cause: unknown) =>
      toast({
        title,
        description: cause instanceof Error ? cause.message : "",
        variant: "destructive",
      }),
    [toast],
  );

  const edit = async (values: SaveAsValues) => {
    if (!editing) return;
    try {
      const saved = await api.update({
        id: editing.id,
        data: {
          ...values,
          description: values.description ?? "",
          expected_updated_at: editing.updated_at,
        },
      });
      useTopologyMapStore.getState().renameSaved(saved, editing.updated_at);
      setEditing(null);
    } catch (cause) {
      fail("The map was not changed", cause);
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setDeleting(null);
    try {
      await api.remove(deleting.id);
      useTopologyMapStore.getState().detachMap(deleting.id);
    } catch (cause) {
      fail("The map was not deleted", cause);
    }
  };

  // Its own name is not taken.
  const checkName = async (input: {
    name: string;
    folder: string;
    visibility: string;
  }) => {
    const check = await api.checkName(input);
    return check.existing_id === editing?.id ? { available: true } : check;
  };

  return (
    <>
      <OpenDialog
        open
        title={manage ? "Manage Maps" : "Open Map"}
        description={
          manage
            ? "Rename, move or delete your saved maps."
            : "Browse and open a saved map."
        }
        noun="Maps"
        items={data?.maps ?? NO_MAPS}
        isLoading={isLoading}
        hasError={Boolean(error)}
        onOpen={(item) => {
          if (!manage) void open(item.id);
          else if (canWrite && mayManage(item.creator_id)) setEditing(item);
        }}
        keepOpen={manage}
        onClose={() => setDialog(null)}
        renderActions={(item) =>
          manage && mayManage(item.creator_id) ? (
            <div className="flex gap-1">
              {canWrite ? (
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Edit ${item.name}`}
                  onClick={() => setEditing(item)}
                >
                  <Pencil className="h-4 w-4" />
                </Button>
              ) : null}
              {canDelete ? (
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Delete ${item.name}`}
                  onClick={() => setDeleting(item)}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              ) : null}
            </div>
          ) : null
        }
      />
      {editing ? (
        <SaveAsDialog
          open
          title="Edit Map"
          description="Rename or move the map, or change who sees it."
          noun="map"
          namePlaceholder="My map"
          idPrefix="map-edit"
          defaultName={editing.name}
          defaultDescription={editing.description ?? ""}
          defaultFolder={editing.folder ?? "/"}
          defaultVisibility={editing.visibility}
          checkName={checkName}
          onSave={(values) => void edit(values)}
          onClose={() => setEditing(null)}
        />
      ) : null}
      <DiscardDialog
        open={deleting !== null}
        title="Delete map?"
        confirmLabel="Delete"
        onCancel={() => setDeleting(null)}
        onConfirm={() => void remove()}
      >
        <span className="font-medium">{deleting?.name}</span> will be deleted
        for everyone.
      </DiscardDialog>
    </>
  );
}
