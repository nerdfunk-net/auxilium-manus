"use client";

import { useDeviceFunctionsQuery } from "@/hooks/queries/use-device-functions";

import { useMapFunctions } from "../hooks/use-map-functions";
import { useTopologyMapStore } from "../stores/topology-map-store";
import { UNKNOWN_FUNCTION } from "../types/device-functions";
import type { Diagram } from "../types/topology-map";
import { allFunctions } from "../utils/device-functions";
import { OptionSelect } from "./option-select";

const AUTOMATIC = "__automatic__";
const MIXED = "__mixed__";

/** What the rules, or the user, make of the selected devices. */
export function DeviceFunctionControl({
  diagram,
  names,
}: {
  diagram: Diagram;
  names: string[];
}) {
  const { data, error } = useMapFunctions(diagram);
  const settings = useDeviceFunctionsQuery();
  const overrides = useTopologyMapStore((state) => state.deviceFunctions);
  const setFunction = useTopologyMapStore((state) => state.setDeviceFunction);

  const chosen = names.map(
    (name) => overrides[name.toLowerCase()] ?? AUTOMATIC,
  );
  const value = chosen.every((c) => c === chosen[0]) ? chosen[0]! : MIXED;
  const found = names.length === 1 ? data?.byRules[names[0]!] : undefined;
  const offered = [
    ...allFunctions(settings.data?.custom_functions ?? []),
    UNKNOWN_FUNCTION,
  ];
  // One that was removed from the settings stays visible on the devices that have it.
  const functions =
    value === AUTOMATIC || value === MIXED || offered.includes(value)
      ? offered
      : [value, ...offered];
  const automatic = found
    ? `Automatic: ${found.function}${found.rule === null ? "" : ` (rule ${found.rule})`}`
    : "Automatic";

  return (
    <div className="space-y-1">
      <p className="text-xs text-muted-foreground">
        Function
        {value === MIXED ? " (mixed)" : ""}
      </p>
      <OptionSelect
        label="Function"
        className="w-full"
        value={value === MIXED ? "" : value}
        options={[
          { value: AUTOMATIC, label: automatic },
          ...functions.map((f) => ({ value: f, label: f })),
        ]}
        onChange={(next) =>
          setFunction(names, next === AUTOMATIC ? null : next)
        }
      />
      {found?.note ? (
        <p className="text-xs text-muted-foreground">{found.note}</p>
      ) : null}
      {data?.warnings.map((warning) => (
        <p key={warning} className="text-xs text-destructive">
          {warning}
        </p>
      ))}
      {error ? (
        <p className="text-xs text-destructive">
          The rules cannot be applied: {error.message}
        </p>
      ) : null}
    </div>
  );
}
