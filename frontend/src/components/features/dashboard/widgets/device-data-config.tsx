"use client";

import { useEffect, useId, useRef, useState } from "react";

import type { DeviceDataQueryParams } from "@/components/features/dashboard/types/dashboard-api";
import type { WidgetSettings } from "@/components/features/dashboard/types/dashboard";
import {
  DEVICE_DATA_MODES,
  NUMERIC_MODES,
  parseDeviceDataMode,
} from "@/components/features/dashboard/widgets/device-data-utils";
import { Combobox } from "@/components/ui/combobox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useDashboardDeviceDataKeysQuery } from "@/hooks/queries/use-dashboard-device-data-keys-query";
import { useDashboardDeviceDataPathsQuery } from "@/hooks/queries/use-dashboard-device-data-paths-query";

interface DeviceDataConfigProps {
  params: DeviceDataQueryParams;
  onChange: (patch: WidgetSettings) => void;
}

interface TextFieldProps {
  label: string;
  value: string;
  placeholder: string;
  listId?: string;
  onCommit: (value: string) => void;
}

/**
 * Text settings are saved on blur, so typing does not write the layout on every key. Closing the
 * form unmounts the field, and a draft that never blurred is saved then.
 */
function TextField({
  label,
  value,
  placeholder,
  listId,
  onCommit,
}: TextFieldProps) {
  const id = useId();
  const [draft, setDraft] = useState(value);
  const latest = useRef({ draft, value, onCommit });
  useEffect(() => {
    latest.current = { draft, value, onCommit };
  });

  useEffect(
    () => () => {
      const { draft: pending, value: saved, onCommit: commit } = latest.current;
      if (pending.trim() !== saved) commit(pending.trim());
    },
    [],
  );

  return (
    <div className="space-y-1">
      <Label className="text-xs" htmlFor={id}>
        {label}
      </Label>
      <Input
        className="h-8 text-xs"
        id={id}
        list={listId}
        onBlur={() => {
          if (draft.trim() !== value) onCommit(draft.trim());
        }}
        onChange={(event) => setDraft(event.target.value)}
        placeholder={placeholder}
        value={draft}
      />
    </div>
  );
}

export function DeviceDataConfig({ params, onChange }: DeviceDataConfigProps) {
  const keysQuery = useDashboardDeviceDataKeysQuery();
  const pathsQuery = useDashboardDeviceDataPathsQuery(params.storageKey);
  const pathListId = useId();
  const keyId = useId();
  const modeId = useId();
  const keyOptions = (keysQuery.data?.keys ?? []).map((key) => ({
    value: key.storage_key,
    label: `${key.storage_key} (${key.records})`,
  }));
  const needsPath = params.mode !== "count_records";

  // A different key is a different document shape: the old path, filter and device do not carry over.
  const handleKeyChange = (storageKey: string) => {
    if (storageKey === params.storageKey) return;
    onChange({ storageKey, attributePath: "", matchValue: "", deviceName: "" });
  };

  const keyEmptyText = keysQuery.isLoading
    ? "Loading storage keys…"
    : keysQuery.error
      ? `Could not load storage keys: ${keysQuery.error.message}`
      : "No stored data yet. Run a workflow with a Store in DB step.";

  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <Label className="text-xs" htmlFor={keyId}>
          Storage key
        </Label>
        <Combobox
          emptyText={keyEmptyText}
          id={keyId}
          inline
          onValueChange={handleKeyChange}
          options={keyOptions}
          placeholder="Choose a storage key…"
          value={params.storageKey}
        />
        <p className="text-xs text-muted-foreground">
          The card reads one key across all devices. A key with a per-device
          placeholder such as {"{nautobot.location.name}"} is a different key
          per device.
        </p>
      </div>

      <div className="space-y-1">
        <Label className="text-xs" htmlFor={modeId}>
          What to show
        </Label>
        <Select
          onValueChange={(mode) =>
            onChange({ mode: parseDeviceDataMode(mode) })
          }
          value={params.mode}
        >
          <SelectTrigger className="h-8 text-xs" id={modeId}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {DEVICE_DATA_MODES.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {option.label} - {option.hint}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {needsPath ? (
        <>
          <TextField
            key={`path:${params.storageKey}:${params.attributePath}`}
            label={
              NUMERIC_MODES.has(params.mode)
                ? "Attribute path (numeric)"
                : "Attribute path (empty = the stored value itself)"
            }
            listId={pathListId}
            onCommit={(attributePath) => onChange({ attributePath })}
            placeholder="e.g. checkmk.agent.status"
            value={params.attributePath}
          />
          <datalist id={pathListId}>
            {(pathsQuery.data?.paths ?? []).map((path) => (
              <option key={path} value={path} />
            ))}
          </datalist>
          <p className="text-xs text-muted-foreground">
            Only single values (text, number, true/false) are shown. Use{" "}
            <code>list[0].field</code> to reach into a list.
            {pathsQuery.error
              ? ` Suggestions failed to load: ${pathsQuery.error.message}`
              : ""}
          </p>
        </>
      ) : null}

      {params.mode === "count_by_value" ? (
        <TextField
          key={`match:${params.storageKey}:${params.matchValue}`}
          label="Only count devices where the value equals (optional)"
          onCommit={(matchValue) => onChange({ matchValue })}
          placeholder="e.g. OK"
          value={params.matchValue}
        />
      ) : null}

      {params.mode === "value" ? (
        <TextField
          key={`device:${params.storageKey}:${params.deviceName}`}
          label="Device name (empty = most recently stored)"
          onCommit={(deviceName) => onChange({ deviceName })}
          placeholder="e.g. switch-01"
          value={params.deviceName}
        />
      ) : null}
    </div>
  );
}
