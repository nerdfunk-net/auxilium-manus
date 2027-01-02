"use client";

import { useCallback, useEffect, useState } from "react";

import { useNautobotConfiguredSourcesQuery } from "@/hooks/queries/use-nautobot-configured-sources-query";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { AddDeviceBar } from "./components/add-device-bar";
import { MapCanvas } from "./components/map-canvas";
import { MapTopbar } from "./components/map-topbar";
import { SelectionPanel } from "./components/selection-panel";
import { SidePanel } from "./components/side-panel";
import { StatusBar } from "./components/status-bar";
import { ItemLibraryDialog } from "./dialogs/item-library-dialog";
import { useDiagramQuery } from "./hooks/use-diagram-query";
import { useReadDevice } from "./hooks/use-read-device";
import { useTopologyMapStore } from "./stores/topology-map-store";
import { type AnnotationKind, MAX_ANNOTATIONS } from "./types/annotations";
import {
  MAX_DEVICES,
  NO_DEVICES,
  type Point,
  type ReadOrigin,
  sameDevice,
} from "./types/topology-map";

export function TopologyMapPage() {
  const sources = useNautobotConfiguredSourcesQuery();
  const user = useAuthStore((state) => state.user);
  const canReadLive = hasPermission(user, "netmiko", "execute");
  const chosenSource = useTopologyMapStore((state) => state.sourceId);
  const adoptSourceId = useTopologyMapStore((state) => state.adoptSourceId);
  const nextOrigin = useTopologyMapStore((state) => state.nextOrigin);
  const credentialId = useTopologyMapStore((state) => state.credentialId);
  const deviceCount = useTopologyMapStore((state) => state.devices.length);
  const selectNode = useTopologyMapStore((state) => state.selectNode);
  const generation = useTopologyMapStore((state) => state.generation);
  const addAnnotation = useTopologyMapStore((state) => state.addAnnotation);
  const annotationsFull = useTopologyMapStore(
    (state) => state.annotations.length >= MAX_ANNOTATIONS,
  );
  // Open while set; `at` is where the button was dropped (`null` for a click).
  const [library, setLibrary] = useState<{ at: Point | null } | null>(null);
  const readDevice = useReadDevice();
  const diagram = useDiagramQuery();

  const sourceIds = sources.data?.map((source) => source.source_id) ?? [];
  const sourceId = chosenSource || (sourceIds[0] ?? "");
  const needsLogin = nextOrigin === "live" && credentialId === null;
  const full = deviceCount >= MAX_DEVICES;

  // Items placed before the sources arrived need one too, to be saved.
  useEffect(() => {
    if (!chosenSource && sourceId) adoptSourceId(sourceId);
  }, [adoptSourceId, chosenSource, sourceId]);
  const blocked = needsLogin
    ? "Choose an SSH login to read devices live."
    : full
      ? `A map holds at most ${MAX_DEVICES} devices.`
      : null;

  const read = useCallback(
    (name: string, origin: ReadOrigin, driver?: string) => {
      const state = useTopologyMapStore.getState();
      if (origin === "live" && state.credentialId === null) {
        // Shows the login choice; the device keeps what it has.
        state.setNextOrigin("live");
        return;
      }
      void readDevice(name, origin, driver);
    },
    [readDevice],
  );

  const add = useCallback(
    (name: string) => {
      // The default source becomes the chosen one with the first device.
      adoptSourceId(sourceId);
      const state = useTopologyMapStore.getState();
      const known = state.devices.some((d) => sameDevice(d.name, name));
      const noLogin =
        state.nextOrigin === "live" && state.credentialId === null;
      // Nothing is selected that will not be on the map.
      if (!known && (noLogin || state.devices.length >= MAX_DEVICES)) return;
      selectNode(name, false);
      if (known) return;
      // A neighbour may be drawn under a longer name than the one it is added by.
      const drawn = diagram.data?.nodes.find(
        (node) =>
          !node.added &&
          node.inventory_name &&
          sameDevice(node.inventory_name, name),
      );
      if (drawn) state.renameDeviceFunction(drawn.name, name);
      read(name, state.nextOrigin);
    },
    [adoptSourceId, diagram.data, read, selectNode, sourceId],
  );

  const openLibrary = useCallback(() => setLibrary({ at: null }), []);
  const dropItem = useCallback((at: Point) => setLibrary({ at }), []);
  const addItem = (kind: AnnotationKind) => {
    addAnnotation(kind, library?.at ?? undefined);
    setLibrary(null);
  };

  const error = sources.error ?? diagram.error;
  // Not with devices that are still to be drawn: the map would show without them.
  const drawing =
    diagram.data ??
    (deviceCount === 0 || diagram.error ? NO_DEVICES : undefined);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <MapTopbar />
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
          {error ? (
            <p role="alert" className="px-4 py-2 text-sm text-destructive">
              {error.message}
            </p>
          ) : null}
          {sources.data && sourceIds.length === 0 ? (
            <p className="px-4 py-2 text-sm text-muted-foreground">
              No Nautobot source is configured.
            </p>
          ) : null}
          {diagram.data &&
          (diagram.data.omitted_nodes > 0 || diagram.data.omitted_links > 0) ? (
            <p className="px-4 py-2 text-sm text-muted-foreground">
              Too large to draw completely: {diagram.data.omitted_nodes} devices
              and {diagram.data.omitted_links} links are left out.
            </p>
          ) : null}
          {!drawing ? (
            <p className="px-4 py-2 text-sm text-muted-foreground">
              Drawing the map…
            </p>
          ) : null}
          {drawing ? (
            <MapCanvas
              key={generation}
              diagram={drawing}
              onAdd={add}
              blocked={blocked}
              onDropItem={dropItem}
            />
          ) : null}
        </div>
        <SidePanel
          onAddItem={openLibrary}
          deviceForm={
            <AddDeviceBar
              sourceIds={sourceIds}
              sourceId={sourceId}
              canReadLive={canReadLive}
              onAdd={add}
              blocked={blocked}
            />
          }
        >
          <SelectionPanel
            diagram={diagram.data}
            canReadLive={canReadLive}
            canAdd={blocked === null}
            onAdd={add}
            onRead={read}
          />
        </SidePanel>
      </div>
      {library ? (
        <ItemLibraryDialog
          full={annotationsFull}
          onAdd={addItem}
          onClose={() => setLibrary(null)}
        />
      ) : null}
      <StatusBar diagram={diagram.data} />
    </div>
  );
}
