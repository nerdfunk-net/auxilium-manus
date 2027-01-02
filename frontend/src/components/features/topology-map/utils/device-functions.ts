import {
  BUILT_IN_FUNCTIONS,
  type DeviceFunctionSettings,
  type DraftSettings,
  UNKNOWN_FUNCTION,
} from "../types/device-functions";
import type { DeviceFunction } from "../types/layout";

export const toDraft = (stored: DeviceFunctionSettings): DraftSettings => ({
  custom_functions: stored.custom_functions,
  rules: stored.rules.map((rule, index) => ({
    ...rule,
    id: `stored-${index}`,
  })),
});

export const fromDraft = (draft: DraftSettings): DeviceFunctionSettings => ({
  custom_functions: draft.custom_functions,
  rules: draft.rules.map((rule) => ({
    source: rule.source,
    field: rule.source === "custom_field" ? rule.field.trim() : "",
    value: rule.value.trim(),
    function: rule.function,
  })),
});

/** Whether every rule has what it needs; the server checks the regular expressions. */
export const isComplete = (draft: DraftSettings): boolean =>
  fromDraft(draft).rules.every(
    (rule) =>
      rule.value !== "" &&
      (rule.source !== "custom_field" || rule.field !== ""),
  );

/** The list with the entry at `index` swapped with its neighbour `step` away. */
export function moved<T>(list: T[], index: number, step: -1 | 1): T[] {
  const to = index + step;
  if (to < 0 || to >= list.length) return list;
  const next = [...list];
  [next[index], next[to]] = [next[to]!, next[index]!];
  return next;
}

export const allFunctions = (custom: string[]): string[] => [
  ...BUILT_IN_FUNCTIONS,
  ...custom,
];

export const isNewFunction = (name: string, custom: string[]): boolean =>
  name !== "" &&
  ![...allFunctions(custom), UNKNOWN_FUNCTION].some(
    (known) => known.toLowerCase() === name.toLowerCase(),
  );

/** What the rules found, with what the user set by hand (by name in lower case) on top. */
export const effectiveFunctions = (
  byRules: Record<string, DeviceFunction>,
  overrides: Record<string, string>,
): Record<string, string> =>
  Object.fromEntries(
    Object.entries(byRules).map(([name, found]) => [
      name,
      overrides[name.toLowerCase()] ?? found.function,
    ]),
  );
