"use client";

import { useMemo, useState } from "react";

import { useCredentialsQuery } from "@/components/features/settings/credentials/hooks/use-credentials-query";
import {
  DevicePicker,
  type PickedDevice,
} from "@/components/shared/device-picker";
import { DiscardDialog } from "@/components/shared/saved-items/discard-dialog";

import { isDirty, useTopologyMapStore } from "../stores/topology-map-store";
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
      className="w-full"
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

  // Another source empties the map, so unsaved changes are asked about, as for New.
  const [askedSource, setAskedSource] = useState<string | null>(null);
  const changeSource = (id: string) => {
    if (isDirty(useTopologyMapStore.getState())) setAskedSource(id);
    else setSourceId(id);
  };

  const origins = canReadLive
    ? [
        { value: "nautobot", label: "Nautobot" },
        { value: "live", label: "Live" },
      ]
    : [{ value: "nautobot", label: "Nautobot" }];

  return (
    <div className="flex flex-col gap-2">
      {sourceIds.length > 1 ? (
        <OptionSelect
          label="Nautobot source"
          className="w-full"
          value={sourceId}
          options={sourceIds.map((id) => ({ value: id, label: id }))}
          onChange={changeSource}
        />
      ) : null}
      <DevicePicker
        className="w-full"
        sourceId={sourceId}
        selected={NOTHING_SELECTED}
        onSelect={(device: PickedDevice) => onAdd(device.name)}
      />
      <OptionSelect
        label="Source"
        className="w-full"
        value={nextOrigin}
        options={origins}
        onChange={(value) => setNextOrigin(value as ReadOrigin)}
      />
      {canReadLive && (nextOrigin === "live" || anyLive) ? (
        <LoginSelect />
      ) : null}
      <DiscardDialog
        open={askedSource !== null}
        confirmLabel="Discard"
        onCancel={() => setAskedSource(null)}
        onConfirm={() => {
          setSourceId(askedSource!);
          setAskedSource(null);
        }}
      >
        Another Nautobot source starts an empty map. Unsaved changes will be
        lost.
      </DiscardDialog>
      {blocked ? (
        <p className="text-sm text-muted-foreground">{blocked}</p>
      ) : null}
    </div>
  );
}
