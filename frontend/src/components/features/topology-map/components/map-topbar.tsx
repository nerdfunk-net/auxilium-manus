"use client";

import { useCallback, useMemo } from "react";

import { FileMenu } from "@/components/shared/saved-items/file-menu";
import { useFileShortcuts } from "@/components/shared/saved-items/use-file-shortcuts";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { useMapPersistence } from "../hooks/use-map-persistence";
import { isDirty, useTopologyMapStore } from "../stores/topology-map-store";
import { MapDialogs } from "./map-dialogs";

/** The name of the open map with the File menu, as on the workflow canvas. */
export function MapTopbar() {
  const user = useAuthStore((state) => state.user);
  const canRead = hasPermission(user, "topology_maps", "read");

  return (
    <header className="flex h-16 shrink-0 items-center justify-between border-b bg-card px-5">
      {canRead ? <SavedMapBar /> : <Title name="Topology Map" />}
    </header>
  );
}

function Title({ name, dirty = false }: { name: string; dirty?: boolean }) {
  return (
    <div>
      <h1 className="text-sm font-semibold" data-testid="map-name">
        {name}
        {dirty ? <span className="ml-1 text-muted-foreground">●</span> : null}
      </h1>
      <p className="text-xs text-muted-foreground">
        Add devices to see how they are connected. Click a device or link to
        work with it.
      </p>
    </div>
  );
}

function SavedMapBar() {
  const persistence = useMapPersistence();
  const sourceId = useTopologyMapStore((state) => state.sourceId);
  const devices = useTopologyMapStore((state) => state.devices);
  const manualLinks = useTopologyMapStore((state) => state.manualLinks);
  const view = useTopologyMapStore((state) => state.view);
  const positions = useTopologyMapStore((state) => state.positions);
  const layout = useTopologyMapStore((state) => state.layout);
  const annotations = useTopologyMapStore((state) => state.annotations);
  const linkStyles = useTopologyMapStore((state) => state.linkStyles);
  const nodeStyles = useTopologyMapStore((state) => state.nodeStyles);
  const deviceFunctions = useTopologyMapStore((state) => state.deviceFunctions);
  const savedSnapshot = useTopologyMapStore((state) => state.savedSnapshot);
  // Not on every selection or panel change: comparing reads the whole map.
  const dirty = useMemo(
    () => isDirty(useTopologyMapStore.getState()),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [
      sourceId,
      devices,
      manualLinks,
      view,
      positions,
      layout,
      annotations,
      linkStyles,
      nodeStyles,
      deviceFunctions,
      savedSnapshot,
    ],
  );
  const {
    savedMap,
    canWrite,
    canDelete,
    isSaving,
    save,
    setDialog,
    requestOpen,
  } = persistence;
  // A device still being read would be saved without its links.
  const reading = devices.some((device) => device.status === "loading");
  const saveDisabled =
    reading ||
    isSaving ||
    (!savedMap &&
      devices.length === 0 &&
      (annotations.length === 0 || sourceId === ""));
  const maySave = canWrite && !saveDisabled;

  const handleSave = useCallback(() => {
    if (maySave) void save();
  }, [maySave, save]);
  const handleSaveAs = useCallback(() => {
    if (maySave) setDialog("save-as");
  }, [maySave, setDialog]);
  useFileShortcuts({
    onSave: handleSave,
    onSaveAs: handleSaveAs,
    onOpen: requestOpen,
  });

  return (
    <>
      <Title name={savedMap?.name ?? "Untitled map"} dirty={dirty} />
      <FileMenu
        onNew={persistence.requestNew}
        onOpen={requestOpen}
        onManage={canWrite || canDelete ? () => setDialog("manage") : undefined}
        onSave={canWrite ? handleSave : undefined}
        onSaveAs={canWrite ? handleSaveAs : undefined}
        saveDisabled={saveDisabled}
      />
      <MapDialogs persistence={persistence} />
    </>
  );
}
