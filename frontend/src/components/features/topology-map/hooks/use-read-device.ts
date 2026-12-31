"use client";

import { useCallback } from "react";

import { useApi } from "@/hooks/use-api";

import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  type MapDevice,
  type NeighborsResponse,
  type ReadOrigin,
  sameDevice,
} from "../types/topology-map";

// The newest read of each device: an older answer that arrives late is dropped.
const latestRead = new Map<string, number>();
let readCount = 0;

/** Reads one device's links and puts the device, with them or with the error, on the map. */
export function useReadDevice() {
  const { apiCall } = useApi();

  return useCallback(
    async (name: string, origin: ReadOrigin, driver = "") => {
      const { sourceId, credentialId, generation, putDevice } =
        useTopologyMapStore.getState();
      const key = name.toLowerCase();
      const read = ++readCount;
      latestRead.set(key, read);
      const device: MapDevice = {
        name,
        origin,
        driver,
        status: "loading",
        error: null,
        ip: null,
        links: [],
        notes: [],
      };
      putDevice(device);
      // Removed, read again or another map or source chosen meanwhile.
      const outdated = () => {
        const now = useTopologyMapStore.getState();
        return (
          latestRead.get(key) !== read ||
          now.generation !== generation ||
          !now.devices.some((d) => sameDevice(d.name, name))
        );
      };
      try {
        const live = origin === "live";
        const answer = await apiCall<NeighborsResponse>(
          `topology-map/neighbors/${origin}`,
          {
            method: "POST",
            body: JSON.stringify({
              source_id: sourceId,
              device_name: name,
              ...(live ? { credential_id: credentialId } : {}),
              ...(live && driver ? { network_driver: driver } : {}),
            }),
          },
        );
        if (outdated()) return;
        putDevice({
          ...device,
          status: "ready",
          ip: answer.ip,
          links: answer.links,
          notes: answer.notes,
        });
      } catch (error) {
        if (outdated()) return;
        putDevice({
          ...device,
          status: "error",
          error:
            error instanceof Error
              ? error.message
              : "The device could not be read",
        });
      }
    },
    [apiCall],
  );
}
