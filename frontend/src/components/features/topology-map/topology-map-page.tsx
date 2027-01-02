"use client";

import { useCallback } from "react";

import { useNautobotConfiguredSourcesQuery } from "@/hooks/queries/use-nautobot-configured-sources-query";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { AddDeviceBar } from "./components/add-device-bar";
import { MapCanvas } from "./components/map-canvas";
import { MapTopbar } from "./components/map-topbar";
import { SelectionPanel } from "./components/selection-panel";
import { SidePanel } from "./components/side-panel";
import { StatusBar } from "./components/status-bar";
import { useDiagramQuery } from "./hooks/use-diagram-query";
import { useReadDevice } from "./hooks/use-read-device";
import { useTopologyMapStore } from "./stores/topology-map-store";
import { MAX_DEVICES, type ReadOrigin, sameDevice } from "./types/topology-map";

export function TopologyMapPage() {
  const sources = useNautobotConfiguredSourcesQuery();
  const user = useAuthStore((state) => state.user);
  const canReadLive = hasPermission(user, "netmiko", "execute");
  const chosenSource = useTopologyMapStore((state) => state.sourceId);
  const setSourceId = useTopologyMapStore((state) => state.setSourceId);
  const nextOrigin = useTopologyMapStore((state) => state.nextOrigin);
  const credentialId = useTopologyMapStore((state) => state.credentialId);
  const deviceCount = useTopologyMapStore((state) => state.devices.length);
  const selectNode = useTopologyMapStore((state) => state.selectNode);
  const generation = useTopologyMapStore((state) => state.generation);
  const readDevice = useReadDevice();
  const diagram = useDiagramQuery();

  const sourceIds = sources.data?.map((source) => source.source_id) ?? [];
  const sourceId = chosenSource || (sourceIds[0] ?? "");
  const needsLogin = nextOrigin === "live" && credentialId === null;
  const full = deviceCount >= MAX_DEVICES;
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
      if (!useTopologyMapStore.getState().sourceId) setSourceId(sourceId);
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
    [diagram.data, read, selectNode, setSourceId, sourceId],
  );

  const error = sources.error ?? diagram.error;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <MapTopbar />
      <div className="flex min-h-0 flex-1 flex-col gap-3 p-4">
        <AddDeviceBar
          sourceIds={sourceIds}
          sourceId={sourceId}
          canReadLive={canReadLive}
          onAdd={add}
          blocked={blocked}
        />
        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {error.message}
          </p>
        ) : null}
        {sources.data && sourceIds.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No Nautobot source is configured.
          </p>
        ) : null}
        {diagram.data &&
        (diagram.data.omitted_nodes > 0 || diagram.data.omitted_links > 0) ? (
          <p className="text-sm text-muted-foreground">
            Too large to draw completely: {diagram.data.omitted_nodes} devices
            and {diagram.data.omitted_links} links are left out.
          </p>
        ) : null}
        {deviceCount > 0 ? (
          <div className="flex min-h-0 flex-1 gap-3">
            {diagram.data ? (
              <MapCanvas
                key={generation}
                diagram={diagram.data}
                onAdd={add}
                blocked={blocked}
              />
            ) : (
              <p className="flex-1 text-sm text-muted-foreground">
                Drawing the map…
              </p>
            )}
            <SidePanel>
              <SelectionPanel
                diagram={diagram.data}
                canReadLive={canReadLive}
                canAdd={blocked === null}
                onAdd={add}
                onRead={read}
              />
            </SidePanel>
          </div>
        ) : null}
      </div>
      <StatusBar diagram={diagram.data} />
    </div>
  );
}
