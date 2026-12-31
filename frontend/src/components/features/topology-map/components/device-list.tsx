"use client";

import { Loader2, RefreshCw, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";

import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  DEVICE_DRIVERS,
  type MapDevice,
  type ReadOrigin,
  sameDevice,
} from "../types/topology-map";
import { OptionSelect } from "./option-select";

const DRIVER_OPTIONS = DEVICE_DRIVERS.map((driver) => ({
  value: driver,
  label: driver,
}));
const ORIGINS = [
  { value: "nautobot", label: "Nautobot" },
  { value: "live", label: "Live" },
];

type Read = (name: string, origin: ReadOrigin, driver?: string) => void;

interface DeviceRowProps {
  device: MapDevice;
  canReadLive: boolean;
  onRead: Read;
}

export function DeviceRow({ device, canReadLive, onRead }: DeviceRowProps) {
  const active = useTopologyMapStore((state) =>
    state.selection.nodes.some((name) => sameDevice(name, device.name)),
  );
  const selectNode = useTopologyMapStore((state) => state.selectNode);
  const remove = useTopologyMapStore((state) => state.removeDevice);

  return (
    <li
      className={`space-y-1 rounded-md border p-2 ${active ? "border-primary bg-accent" : ""}`}
    >
      <div className="flex items-center gap-1">
        <button
          type="button"
          aria-pressed={active}
          className="min-w-0 flex-1 truncate text-left text-sm font-medium"
          onClick={() => selectNode(device.name, false)}
        >
          {device.name}
        </button>
        {device.status === "loading" ? (
          <Loader2 className="h-4 w-4 animate-spin" aria-label="Reading" />
        ) : null}
        <OptionSelect
          label={`Source of ${device.name}`}
          className="h-8 w-28"
          value={device.origin}
          options={canReadLive ? ORIGINS : ORIGINS.slice(0, 1)}
          onChange={(origin) =>
            onRead(device.name, origin as ReadOrigin, device.driver)
          }
        />
        <Button
          variant="ghost"
          size="sm"
          aria-label={`Read ${device.name} again`}
          onClick={() => onRead(device.name, device.origin, device.driver)}
        >
          <RefreshCw className="h-4 w-4" />
        </Button>
        <Button
          variant="ghost"
          size="sm"
          aria-label={`Remove ${device.name}`}
          onClick={() => remove(device.name)}
        >
          <Trash2 className="h-4 w-4" />
        </Button>
      </div>
      {device.error ? (
        <p role="alert" className="text-xs text-destructive">
          {device.error}
        </p>
      ) : null}
      {device.status === "error" && device.origin === "live" ? (
        <OptionSelect
          label={`Device type of ${device.name}`}
          className="h-8 w-full"
          value={device.driver}
          options={DRIVER_OPTIONS}
          onChange={(driver) => onRead(device.name, "live", driver)}
        />
      ) : null}
      {device.status === "ready" && device.links.length === 0 ? (
        <p className="text-xs text-muted-foreground">No links found.</p>
      ) : null}
      {device.notes.map((note) => (
        <p key={note} className="text-xs text-muted-foreground">
          {note}
        </p>
      ))}
    </li>
  );
}

export function DeviceList({
  canReadLive,
  onRead,
}: {
  canReadLive: boolean;
  onRead: Read;
}) {
  const devices = useTopologyMapStore((state) => state.devices);

  return (
    <section className="space-y-2">
      <h2 className="text-sm font-semibold">Devices</h2>
      <ul className="space-y-2">
        {devices.map((device) => (
          <DeviceRow
            key={device.name}
            device={device}
            canReadLive={canReadLive}
            onRead={onRead}
          />
        ))}
      </ul>
    </section>
  );
}
