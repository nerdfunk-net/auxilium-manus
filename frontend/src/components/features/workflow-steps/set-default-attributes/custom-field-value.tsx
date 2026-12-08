"use client";

import { useMemo } from "react";

import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useGetNautobotDevicesFieldValuesQuery } from "@/hooks/queries/use-get-nautobot-devices-field-values-query";

import { NautobotListHint } from "./nautobot-list-hint";
import { splitList } from "./set-default-attributes-config";
import type { CustomFieldValueType } from "./types";
import { ValueChecklist } from "./value-checklist";

const UNSET_OPTION = "__unset__";

interface CustomFieldValueProps {
  sourceId: string;
  name: string;
  /** Nautobot field type; empty for a field Nautobot did not return. */
  type: string;
  value: CustomFieldValueType;
  disabled: boolean;
  onChange: (value: CustomFieldValueType) => void;
}

function asText(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}

function asList(value: CustomFieldValueType): string[] {
  if (Array.isArray(value)) return value.map(asText);
  return splitList(asText(value));
}

interface DropdownProps {
  name: string;
  options: string[];
  current: string;
  disabled: boolean;
  onChange: (value: string) => void;
}

/** Pick one value. A current value missing from `options` stays listed. */
function Dropdown({ name, options, current, disabled, onChange }: DropdownProps) {
  const unknown = current !== "" && !options.includes(current);
  return (
    <Select
      value={current || UNSET_OPTION}
      onValueChange={(next) => onChange(next === UNSET_OPTION ? "" : next)}
    >
      <SelectTrigger aria-label={`Value of ${name}`} className="h-8 text-xs" disabled={disabled}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value={UNSET_OPTION}>No value</SelectItem>
        {options.map((option) => (
          <SelectItem key={option} value={option}>
            {option}
          </SelectItem>
        ))}
        {unknown ? (
          <SelectItem value={current}>
            {options.length > 0 ? `${current} (not in Nautobot)` : current}
          </SelectItem>
        ) : null}
      </SelectContent>
    </Select>
  );
}

const BOOLEAN_OPTIONS = ["true", "false"];

function ChoiceValue({ sourceId, name, type, value, disabled, onChange }: CustomFieldValueProps) {
  const { data, isLoading, isError } = useGetNautobotDevicesFieldValuesQuery({
    sourceId,
    field: `cf_${name}`,
  });
  const options = useMemo(() => data?.values.map((item) => item.value) ?? [], [data]);
  const hint = (
    <NautobotListHint
      sourceId={sourceId}
      isLoading={isLoading}
      isError={isError}
      count={options.length}
      what="choices"
    />
  );

  if (type === "multi-select") {
    return (
      <div className="space-y-1">
        {hint}
        <ValueChecklist
          name={name}
          options={options}
          selected={asList(value)}
          disabled={disabled}
          markUnknown={options.length > 0}
          onChange={onChange}
        />
      </div>
    );
  }

  return (
    <div className="space-y-1">
      {hint}
      <Dropdown
        name={name}
        options={options}
        current={asText(value)}
        disabled={disabled}
        onChange={onChange}
      />
    </div>
  );
}

/** The value control that fits the field's type. */
export function CustomFieldValue(props: CustomFieldValueProps) {
  const { name, type, value, disabled, onChange } = props;
  if (type === "select" || type === "multi-select") {
    return <ChoiceValue {...props} />;
  }
  if (type === "boolean") {
    return (
      <Dropdown
        name={name}
        options={BOOLEAN_OPTIONS}
        current={asText(value).toLowerCase()}
        disabled={disabled}
        onChange={(next) => onChange(next === "" ? "" : next === "true")}
      />
    );
  }
  return (
    <Input
      aria-label={`Value of ${name}`}
      className="h-8 text-xs disabled:opacity-50"
      // A list or object on a field Nautobot did not describe is shown, never turned into text.
      disabled={disabled || (type === "" && typeof value !== "string")}
      placeholder={type === "json" ? '{"key": "value"}' : "Value"}
      value={asText(value)}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}
