import type { CustomField } from "@/components/features/inventory/types/device-selector";

import { splitList } from "./set-default-attributes-config";
import type { CustomFieldSpec, CustomFieldValueType } from "./types";

const REDACTED_PLACEHOLDER = "***REDACTED***";

type Coerced = { value: CustomFieldValueType } | { problem: string };

function coerceValue(
  type: string,
  value: CustomFieldValueType,
  saved: CustomFieldValueType | undefined,
): Coerced {
  // A stored value the API showed redacted is echoed back; the server restores it.
  if (typeof value !== "string" || value.trim() === "" || value === REDACTED_PLACEHOLDER) {
    return { value };
  }
  const text = value.trim();

  if (type === "multi-select") return { value: splitList(text) };
  if (type === "boolean") {
    const lower = text.toLowerCase();
    return lower === "true" || lower === "false"
      ? { value: lower === "true" }
      : { problem: "must be true or false" };
  }
  if (type === "integer") {
    return /^[+-]?\d+$/.test(text) && Number.isSafeInteger(Number(text))
      ? { value: Number(text) }
      : { problem: "must be a whole number" };
  }
  if (type === "json") {
    try {
      return { value: JSON.parse(text) as CustomFieldValueType };
    } catch {
      // A saved string that was not touched is a JSON string value already.
      return value === saved ? { value } : { problem: "must be valid JSON" };
    }
  }
  return { value };
}

/** Converts each ticked value to the type of its Nautobot field. */
export function coerceCustomFields(
  specs: Record<string, CustomFieldSpec>,
  fields: CustomField[],
  saved: Record<string, CustomFieldSpec>,
): { fields: Record<string, CustomFieldSpec>; errors: string[] } {
  const byName = new Map(fields.map((field) => [field.name, field]));
  const errors: string[] = [];
  const entries = Object.entries(specs).map(([name, spec]) => {
    const field = byName.get(name);
    if (!field || !spec.enabled) return [name, spec] as const;
    const result = coerceValue(field.type ?? "", spec.value, saved[name]?.value);
    if ("problem" in result) {
      errors.push(`${field.label || name} ${result.problem}.`);
      return [name, spec] as const;
    }
    return [name, { ...spec, value: result.value }] as const;
  });
  return { fields: Object.fromEntries(entries), errors };
}
