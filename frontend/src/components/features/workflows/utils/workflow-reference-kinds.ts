/**
 * Every step setting that points at an object of the system a workflow was exported from.
 * The importer asks for a replacement of each of these (see workflow-import.ts). One table, so a
 * new id-valued setting of the step registry cannot be forgotten: `workflow-reference-kinds.test.ts`
 * compares it with `backend/workflow_steps/registry.yaml`.
 */

export type ReferenceValueType = "number" | "string";

/**
 * - `source`: a configured source, identified by a slug the operator chose. Kept when it exists on
 *   the target, asked when it does not.
 * - `database-id`: a counter of this application's database. The same number can be another object on
 *   the target, so it is asked for every time (never "kept because it exists").
 */
export type ReferenceKindGroup = "source" | "database-id";

export interface ReferenceKind {
  configKey: string;
  valueType: ReferenceValueType;
  group: ReferenceKindGroup;
  label: string;
  /** Config key that stores the display name of the target next to the id, if the step keeps one. */
  nameKey?: string;
}

export const SOURCE_REFERENCE_KINDS: readonly ReferenceKind[] = [
  { configKey: "nautobot_source_id", valueType: "string", group: "source", label: "Nautobot source" },
  { configKey: "mattermost_source_id", valueType: "string", group: "source", label: "Mattermost source" },
  { configKey: "batfish_source_id", valueType: "string", group: "source", label: "Batfish source" },
  { configKey: "pyats_source_id", valueType: "string", group: "source", label: "pyATS source" },
  { configKey: "ttp_source_id", valueType: "string", group: "source", label: "TTP source" },
  { configKey: "aci_source_id", valueType: "string", group: "source", label: "ACI source" },
  { configKey: "ise_source_id", valueType: "string", group: "source", label: "ISE source" },
  { configKey: "agent_source_id", valueType: "string", group: "source", label: "Agent source" },
  {
    configKey: "catalyst_center_source_id",
    valueType: "string",
    group: "source",
    label: "Catalyst Center source",
  },
];

export const DATABASE_ID_REFERENCE_KINDS: readonly ReferenceKind[] = [
  { configKey: "git_repository_id", valueType: "number", group: "database-id", label: "Git repository" },
  { configKey: "template_id", valueType: "number", group: "database-id", label: "Template" },
  {
    configKey: "workflow_id",
    valueType: "number",
    group: "database-id",
    label: "Workflow to start",
    nameKey: "workflow_name",
  },
  {
    configKey: "deploy_workflow_id",
    valueType: "number",
    group: "database-id",
    label: "Deploy workflow",
    nameKey: "deploy_workflow_name",
  },
  {
    configKey: "inventory_id",
    valueType: "number",
    group: "database-id",
    label: "Saved inventory",
    nameKey: "inventory_name",
  },
  {
    configKey: "connection_id",
    valueType: "number",
    group: "database-id",
    label: "Secret Manager connection",
    nameKey: "connection_name",
  },
];

export const REFERENCE_KINDS: readonly ReferenceKind[] = [
  ...SOURCE_REFERENCE_KINDS,
  ...DATABASE_ID_REFERENCE_KINDS,
];

/**
 * Id-like registry settings that need no remap, with the reason:
 * - node ids point inside the same workflow;
 * - the rest are ids of objects in the Nautobot instance, not of this application
 *   (the importer only warns about them, see Nautobot-side ids in the plan).
 */
export const IGNORED_ID_SETTINGS: readonly string[] = [
  "source_step_node_id",
  "source_step_node_ids",
  "device_ids",
  "device_id",
  "ip_id",
  "vlan_id",
  "prefix_id",
  "job_id",
];
