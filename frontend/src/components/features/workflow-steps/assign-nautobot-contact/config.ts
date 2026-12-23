export const ASSIGNMENTS_KEY = "assignments";
export const MODE_KEY = "mode";
export const DRY_RUN_KEY = "dry_run";

export type AssignMode = "add" | "replace";
export type AssignmentKind = "contact" | "team";

/** One entry of `assignments`; the names are labels, the backend acts on the ids. */
export interface Assignment {
  kind: AssignmentKind;
  id: string;
  name: string;
  role_id: string;
  role_name: string;
  status_id: string;
  status_name: string;
}

export const EMPTY_ASSIGNMENT: Assignment = {
  kind: "contact",
  id: "",
  name: "",
  role_id: "",
  role_name: "",
  status_id: "",
  status_name: "",
};

export function assignmentsFromConfig(
  config: Record<string, unknown>,
): Assignment[] {
  const raw = config[ASSIGNMENTS_KEY];
  if (!Array.isArray(raw)) return [];
  return raw.map((entry) => ({
    ...EMPTY_ASSIGNMENT,
    ...(entry as Partial<Assignment>),
  }));
}

export function modeFromConfig(config: Record<string, unknown>): AssignMode {
  return config[MODE_KEY] === "replace" ? "replace" : "add";
}

export function isComplete(assignment: Assignment): boolean {
  return Boolean(assignment.id && assignment.role_id && assignment.status_id);
}
