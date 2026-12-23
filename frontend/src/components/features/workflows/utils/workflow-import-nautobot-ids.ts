/**
 * Settings that name an object of the Nautobot instance by its id. Those ids belong to the Nautobot
 * the workflow was written against, not to this application, so the importer cannot remap them. It
 * lists them so the user checks them against the Nautobot of the target system.
 */

export interface NautobotIdReference {
  stepTitle: string;
  kind: string;
  field: string;
  /** How many ids the field holds. */
  count: number;
}

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Single-id settings; a `{path}` expression is resolved per device and is not an id. */
const LITERAL_ID_FIELDS = ["job_id", "job_uuid", "ip_id", "vlan_id", "prefix_id", "device_id"] as const;

function isUuid(value: unknown): boolean {
  return typeof value === "string" && UUID_PATTERN.test(value.trim());
}

function countFilterUuids(tree: unknown): number {
  if (typeof tree !== "object" || tree === null) return 0;
  const record = tree as Record<string, unknown>;
  if (Array.isArray(record.items)) {
    return record.items.reduce<number>((sum, item) => sum + countFilterUuids(item), 0);
  }
  return isUuid(record.value) ? 1 : 0;
}

/** `assignments` of assign-nautobot-contact: contact or team, role and status ids. */
function countAssignmentUuids(assignments: unknown): number {
  if (!Array.isArray(assignments)) return 0;
  return assignments
    .flatMap((entry) => {
      const record = (entry ?? {}) as Record<string, unknown>;
      return [record.id, record.role_id, record.status_id];
    })
    .filter(isUuid).length;
}

export function collectNautobotIdReferences(
  canvasNodes: Record<string, unknown>[],
): NautobotIdReference[] {
  const found: NautobotIdReference[] = [];
  for (const node of canvasNodes) {
    const data = node.data;
    if (typeof data !== "object" || data === null) continue;
    const dataRecord = data as Record<string, unknown>;
    const config = dataRecord.pluginConfig;
    if (typeof config !== "object" || config === null) continue;
    const pluginConfig = config as Record<string, unknown>;
    const kind = typeof dataRecord.kind === "string" ? dataRecord.kind : "";
    const stepTitle =
      typeof dataRecord.title === "string" && dataRecord.title.trim() ? dataRecord.title : kind;
    const add = (field: string, count: number) => {
      if (count > 0) found.push({ stepTitle, kind, field, count });
    };

    for (const field of LITERAL_ID_FIELDS) add(field, isUuid(pluginConfig[field]) ? 1 : 0);
    const deviceIds = pluginConfig.device_ids;
    add("device_ids", Array.isArray(deviceIds) ? deviceIds.length : 0);
    add("device_filter", countFilterUuids(pluginConfig.device_filter));
    add("assignments", countAssignmentUuids(pluginConfig.assignments));
  }
  return found;
}

export interface ChildRunInputReference {
  stepTitle: string;
  /** Names of the inputs the step passes to the workflow it starts. */
  inputNames: string[];
}

/**
 * `start-workflow` steps that pass inputs to the child workflow. What an input holds depends on the
 * child's declaration (a reference input takes an inventory id or a credential name of the source
 * system), which is not known here, so the importer lists them for the user to check.
 */
export function collectChildRunInputReferences(
  canvasNodes: Record<string, unknown>[],
): ChildRunInputReference[] {
  const found: ChildRunInputReference[] = [];
  for (const node of canvasNodes) {
    const data = node.data;
    if (typeof data !== "object" || data === null) continue;
    const dataRecord = data as Record<string, unknown>;
    const config = dataRecord.pluginConfig;
    if (typeof config !== "object" || config === null) continue;
    const runInputs = (config as Record<string, unknown>).run_inputs;
    if (typeof runInputs !== "object" || runInputs === null || Array.isArray(runInputs)) continue;
    const inputNames = Object.keys(runInputs);
    if (inputNames.length === 0) continue;
    const kind = typeof dataRecord.kind === "string" ? dataRecord.kind : "";
    const stepTitle =
      typeof dataRecord.title === "string" && dataRecord.title.trim() ? dataRecord.title : kind;
    found.push({ stepTitle, inputNames });
  }
  return found;
}
