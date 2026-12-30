export const NEIGHBORS_PATH_KEY = "neighbors_path";
export const MODE_KEY = "mode";
export const SYNC_SCOPE_KEY = "sync_scope";
export const CABLE_STATUS_KEY = "cable_status";
export const DRY_RUN_KEY = "dry_run";

export const MODE_OPTIONS = [
  {
    value: "add_only",
    label: "Add only",
    description: "Create missing cables. A port that is already cabled elsewhere is skipped.",
  },
  {
    value: "replace",
    label: "Replace conflicting",
    description: "Remove the old cable on a reported port, then add the new one.",
  },
  {
    value: "sync",
    label: "Sync",
    description: "Like replace, and also remove cables that no device reports.",
  },
] as const;

export const SYNC_SCOPE_OPTIONS = [
  { value: "run_devices", label: "Both ends in this run" },
  { value: "all_cables", label: "All cables of the device" },
] as const;

export const NO_PATH_PROBLEM = "neighbors_path is not configured";

const textOr = (config: Record<string, unknown>, key: string, fallback: string) => {
  const value = config[key];
  return typeof value === "string" && value.trim() ? value : fallback;
};

export const modeFromConfig = (config: Record<string, unknown>) =>
  textOr(config, MODE_KEY, "add_only");

export const syncScopeFromConfig = (config: Record<string, unknown>) =>
  textOr(config, SYNC_SCOPE_KEY, "run_devices");

const OFF_SPELLINGS = new Set(["0", "false", "no", "off", ""]);

/** On unless it is stored as off, spelled as the backend's boolean parser reads it. */
export function isDryRun(config: Record<string, unknown>): boolean {
  const value = config[DRY_RUN_KEY];
  if (typeof value === "string") return !OFF_SPELLINGS.has(value.trim().toLowerCase());
  return value !== false && value !== 0;
}

/** The configuration problems the panel shows as warnings (empty = complete). */
export function configProblems(config: Record<string, unknown>): string[] {
  return textOr(config, NEIGHBORS_PATH_KEY, "") ? [] : [NO_PATH_PROBLEM];
}
