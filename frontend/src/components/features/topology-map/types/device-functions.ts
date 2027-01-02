/** Device function rules (backend `models/topology_map_functions.py`). */
export type RuleSource = "tag" | "custom_field" | "role" | "name";

export interface FunctionRule {
  source: RuleSource;
  /** The custom field to look at; empty for every other source. */
  field: string;
  value: string;
  function: string;
}

export interface DeviceFunctionSettings {
  custom_functions: string[];
  rules: FunctionRule[];
}

/** A rule while it is edited; `id` only keeps the rows apart. */
export interface DraftRule extends FunctionRule {
  id: string;
}

export interface DraftSettings {
  custom_functions: string[];
  rules: DraftRule[];
}

export const BUILT_IN_FUNCTIONS = [
  "Core",
  "Distribution",
  "Access",
  "WAN router",
  "Firewall",
  "Spine",
  "Leaf",
  "Border",
  "Server",
  "AP",
] as const;

export const UNKNOWN_FUNCTION = "Unknown";
export const MAX_RULES = 200;
export const MAX_CUSTOM_FUNCTIONS = 30;

export interface ResolveDevice {
  /** As drawn. */
  name: string;
  /** Its name in Nautobot; `null` for a neighbour that is not there. */
  inventory_name: string | null;
}
