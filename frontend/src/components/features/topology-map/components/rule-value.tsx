"use client";

import { Combobox } from "@/components/ui/combobox";
import { Input } from "@/components/ui/input";
import { useGetNautobotDevicesFieldValuesQuery } from "@/hooks/queries/use-get-nautobot-devices-field-values-query";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { DraftRule } from "../types/device-functions";

/** The custom fields come as `cf_<key>`; a rule names the key. */
const PREFIX = "cf_";

interface PickOrTypeProps {
  label: string;
  /** The Nautobot field whose values are offered; empty for free text. */
  nautobotField: string;
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  maxLength: number;
  className: string;
  /** Turns an offered value into what the rule stores. */
  stored?: (value: string) => string;
}

/**
 * A choice of what the map's Nautobot source has. Typed where there is nothing to choose from:
 * a field without choices, or a source that cannot be read.
 */
function PickOrType({
  label,
  nautobotField,
  value,
  onChange,
  placeholder,
  maxLength,
  className,
  stored = (v) => v,
}: PickOrTypeProps) {
  const sourceId = useTopologyMapStore((state) => state.sourceId);
  const { data, isLoading } = useGetNautobotDevicesFieldValuesQuery({
    sourceId,
    field: nautobotField,
  });
  const offered = (data?.values ?? []).map((option) => ({
    value: stored(option.value),
    label: option.label,
  }));

  if (!isLoading && offered.length === 0) {
    return (
      <Input
        aria-label={label}
        className={className}
        maxLength={maxLength}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    );
  }

  // A saved value this source does not have stays visible.
  const options =
    value === "" || offered.some((option) => option.value === value)
      ? offered
      : [{ value, label: value }, ...offered];
  return (
    <div className={className}>
      <Combobox
        aria-label={label}
        disabled={isLoading}
        // Over the rows below, and not cut off by the scrolling dialog.
        portal
        options={options}
        placeholder={isLoading ? "Loading…" : placeholder}
        value={value}
        onValueChange={onChange}
      />
    </div>
  );
}

interface RuleValueProps {
  name: string;
  rule: DraftRule;
  onChange: (patch: Partial<DraftRule>) => void;
}

/** What a rule looks for: a tag, a role, a custom field and its value, or a name expression. */
export function RuleValue({ name, rule, onChange }: RuleValueProps) {
  const value = (nautobotField: string, placeholder: string) => (
    <PickOrType
      // A new field has other values; what was typed or offered before is not kept.
      key={nautobotField}
      label={`${name} value`}
      nautobotField={nautobotField}
      className="min-w-0 flex-1"
      maxLength={200}
      placeholder={placeholder}
      value={rule.value}
      onChange={(next) => onChange({ value: next })}
    />
  );

  if (rule.source === "name") {
    return value("", "Regular expression, e.g. ^core-");
  }
  if (rule.source === "tag") return value("tag", "Tag");
  if (rule.source === "role") return value("role", "Role");
  return (
    <>
      <PickOrType
        label={`${name} field`}
        nautobotField="custom_fields"
        className="w-32 shrink-0"
        maxLength={100}
        placeholder="Field"
        value={rule.field}
        stored={(v) => v.slice(PREFIX.length)}
        onChange={(field) => onChange({ field, value: "" })}
      />
      {value(rule.field ? `${PREFIX}${rule.field}` : "", "Value")}
    </>
  );
}
