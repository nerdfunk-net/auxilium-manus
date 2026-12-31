"use client";

import { useMemo } from "react";

import { useCredentialsQuery } from "@/components/features/settings/credentials/hooks/use-credentials-query";
import {
  DevicePicker,
  type PickedDevice,
} from "@/components/shared/device-picker";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { ReadOrigin } from "../types/topology-map";
import { OptionSelect } from "./option-select";

interface AddDeviceBarProps {
  sourceIds: string[];
  sourceId: string;
  canReadLive: boolean;
  onAdd: (name: string) => void;
  /** Why no device can be added right now, or `null`. */
  blocked: string | null;
}

const NOTHING_SELECTED = null;

function LoginSelect() {
  const credentials = useCredentialsQuery();
  const credentialId = useTopologyMapStore((state) => state.credentialId);
  const setCredentialId = useTopologyMapStore((state) => state.setCredentialId);
  const logins = useMemo(
    () =>
      (credentials.data?.credentials ?? [])
        .filter((credential) => credential.type === "ssh")
        .map((credential) => ({
          value: String(credential.id),
          label: credential.name,
        })),
    [credentials.data?.credentials],
  );

  return (
    <OptionSelect
      label="SSH login"
      className="w-48"
      value={credentialId === null ? "" : String(credentialId)}
      options={logins}
      onChange={(value) => setCredentialId(Number(value))}
    />
  );
}

export function AddDeviceBar({
  sourceIds,
  sourceId,
  canReadLive,
  onAdd,
  blocked,
}: AddDeviceBarProps) {
  const setSourceId = useTopologyMapStore((state) => state.setSourceId);
  const nextOrigin = useTopologyMapStore((state) => state.nextOrigin);
  const setNextOrigin = useTopologyMapStore((state) => state.setNextOrigin);
  const anyLive = useTopologyMapStore((state) =>
    state.devices.some((d) => d.origin === "live"),
  );

  const origins = canReadLive
    ? [
        { value: "nautobot", label: "Nautobot" },
        { value: "live", label: "Live" },
      ]
    : [{ value: "nautobot", label: "Nautobot" }];

  return (
    <div className="flex flex-wrap items-start gap-2">
      {sourceIds.length > 1 ? (
        <OptionSelect
          label="Nautobot source"
          value={sourceId}
          options={sourceIds.map((id) => ({ value: id, label: id }))}
          onChange={setSourceId}
        />
      ) : null}
      <DevicePicker
        sourceId={sourceId}
        selected={NOTHING_SELECTED}
        onSelect={(device: PickedDevice) => onAdd(device.name)}
      />
      <OptionSelect
        label="Source"
        value={nextOrigin}
        options={origins}
        onChange={(value) => setNextOrigin(value as ReadOrigin)}
      />
      {canReadLive && (nextOrigin === "live" || anyLive) ? (
        <LoginSelect />
      ) : null}
      {blocked ? (
        <p className="self-center text-sm text-muted-foreground">{blocked}</p>
      ) : null}
    </div>
  );
}
