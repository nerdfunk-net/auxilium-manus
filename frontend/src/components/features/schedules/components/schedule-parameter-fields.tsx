"use client";

import { useMemo } from "react";

import { Combobox, type ComboboxOption } from "@/components/ui/combobox";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useCredentialsQuery } from "@/components/features/settings/credentials/hooks/use-credentials-query";
import { useSavedInventoriesQuery } from "@/hooks/queries/use-saved-inventories-query";
import { useHasPermission } from "@/hooks/use-has-permission";
import type { StaticAttributeDef } from "@/components/features/workflows/types/workflow-persistence";

import { RunInputAttributeField } from "@/components/features/workflows/components/run-input-attribute-field";
import {
  EMPTY_ASK_CONFIGS,
  type AskAttributesConfig,
} from "@/components/features/workflows/utils/ask-attributes";
import {
  EMPTY_DEVICE_PARAM_CONFIGS,
  type DeviceParamConfig,
} from "@/components/features/workflows/utils/device-param-hints";

interface ScheduleParameterFieldsProps {
  attributes: StaticAttributeDef[];
  values: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  /** From ``computeDeviceParamConfigs(workflow.canvas_nodes)``. */
  deviceParamConfigs?: Record<string, DeviceParamConfig>;
  /** From ``computeAskAttributeConfigs(workflow.canvas_nodes)``. */
  askConfigs?: Record<string, AskAttributesConfig>;
  /** Editing a schedule: an input it does not store stays unset until a field is changed. */
  keepsUnstored?: boolean;
}

export function ScheduleParameterFields({
  attributes,
  values,
  onChange,
  deviceParamConfigs = EMPTY_DEVICE_PARAM_CONFIGS,
  askConfigs = EMPTY_ASK_CONFIGS,
  keepsUnstored = false,
}: ScheduleParameterFieldsProps) {
  const needsInventory = attributes.some(
    (a) => a.type === "reference" && a.ref_kind === "inventory",
  );
  const needsCredential = attributes.some(
    (a) => a.type === "reference" && a.ref_kind === "credential",
  );

  const inventoriesQuery = useSavedInventoriesQuery({ enabled: needsInventory });
  const canReadCredentials = useHasPermission("credentials", "read");
  const credentialsQuery = useCredentialsQuery({
    enabled: needsCredential && canReadCredentials,
  });

  const inventoryOptions = useMemo<ComboboxOption[]>(
    () =>
      (inventoriesQuery.data ?? []).map((inv) => ({
        value: String(inv.id),
        label: inv.scope === "private" ? `${inv.name} (private)` : inv.name,
      })),
    [inventoriesQuery.data],
  );

  const sshCredentials = useMemo(
    () => (credentialsQuery.data?.credentials ?? []).filter((c) => c.type === "ssh"),
    [credentialsQuery.data],
  );

  const setValue = (name: string, value: unknown) => {
    onChange({ ...values, [name]: value });
  };

  if (attributes.length === 0) {
    return (
      <p className="text-[12px] text-muted-foreground">
        This workflow declares no run parameters.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      {attributes.map((attr) => {
        const current = values[attr.name];
        const label = (
          <Label className="font-mono text-xs font-medium" htmlFor={`param-${attr.name}`}>
            {askConfigs[attr.name]?.title ?? attr.name}
            {attr.required ? <span className="text-destructive"> *</span> : null}
          </Label>
        );

        if (attr.type === "reference" && attr.ref_kind === "inventory") {
          return (
            <div key={attr.name} className="grid gap-1">
              {label}
              <Combobox
                options={inventoryOptions}
                value={current != null && current !== "" ? String(current) : ""}
                onValueChange={(v) => setValue(attr.name, Number(v))}
                placeholder={inventoriesQuery.isLoading ? "Loading inventories…" : "Select an inventory"}
                searchPlaceholder="Search inventories…"
                emptyText="No inventories found"
                disabled={inventoriesQuery.isLoading}
                id={`param-${attr.name}`}
                inline
              />
            </div>
          );
        }

        if (attr.type === "reference" && attr.ref_kind === "credential" && !canReadCredentials) {
          // The list request is skipped without the permission; an empty select would look like "no credentials exist".
          return (
            <div key={attr.name} className="grid gap-1">
              {label}
              <p className="text-[12px] text-muted-foreground">
                You need the credentials:read permission to choose a credential here.
              </p>
            </div>
          );
        }

        if (attr.type === "reference" && attr.ref_kind === "credential") {
          return (
            <div key={attr.name} className="grid gap-1">
              {label}
              <Select
                value={current != null ? String(current) : ""}
                onValueChange={(v) => setValue(attr.name, v)}
              >
                <SelectTrigger id={`param-${attr.name}`}>
                  <SelectValue placeholder="Select an SSH credential" />
                </SelectTrigger>
                <SelectContent>
                  {sshCredentials.map((cred) => (
                    <SelectItem key={cred.id} value={cred.name}>
                      {cred.name}
                      {cred.visibility === "private" ? " (private)" : ""}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          );
        }

        if (attr.type === "boolean") {
          return (
            <div key={attr.name} className="flex items-center justify-between gap-2">
              {label}
              <RunInputAttributeField
                id={`param-${attr.name}`}
                attr={attr}
                value={current}
                deviceParamConfigs={deviceParamConfigs}
                onChange={(next) => setValue(attr.name, next)}
              />
            </div>
          );
        }

        return (
          <div key={attr.name} className="grid gap-1">
            {label}
            {keepsUnstored && attr.type === "attributes" && current === undefined ? (
              <p className="text-[11px] text-muted-foreground">
                Not set on this schedule: the step&apos;s saved values apply, following Overwrite.
                Changing a field below stores all of them as answers.
              </p>
            ) : null}
            <RunInputAttributeField
              id={`param-${attr.name}`}
              attr={attr}
              value={current}
              deviceParamConfigs={deviceParamConfigs}
              askConfigs={askConfigs}
              onChange={(next) => setValue(attr.name, next)}
            />
          </div>
        );
      })}
    </div>
  );
}
