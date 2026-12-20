import type { Credential } from "@/components/features/settings/credentials/types";
import type { Template } from "@/components/features/templates/types";
import { templateToExportPayload } from "@/components/features/templates/utils/template-export";

import type { ReferenceTarget } from "./workflow-import";
import { DATABASE_ID_REFERENCE_KINDS } from "./workflow-reference-kinds";
import type {
  WorkflowExportGitRepositoryRef,
  WorkflowExportCredentialRef,
  WorkflowExportTemplate,
} from "../types/workflow-export";

/** `send-webhook` reads `credential_reference` only when it authenticates (not `auth_type` none). */
function webhookUsesCredential(config: Record<string, unknown>): boolean {
  return ["basic", "bearer", "header"].includes(String(config.auth_type ?? "none"));
}

export function slugifyWorkflowName(name: string): string {
  const slug = name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "workflow";
}

/**
 * Collect unique non-empty credential_reference values from canvas node
 * pluginConfig blobs.
 */
export function collectCredentialReferencesFromCanvas(
  canvasNodes: Record<string, unknown>[],
): string[] {
  const names = new Set<string>();

  for (const node of canvasNodes) {
    const data = node.data;
    if (typeof data !== "object" || data === null) continue;
    const pluginConfig = (data as Record<string, unknown>).pluginConfig;
    if (typeof pluginConfig !== "object" || pluginConfig === null) continue;
    const config = pluginConfig as Record<string, unknown>;
    // A webhook with auth_type "none" ignores a leftover credential_reference.
    if ((data as Record<string, unknown>).kind === "send-webhook" && !webhookUsesCredential(config)) {
      continue;
    }
    const ref = config.credential_reference;
    if (typeof ref !== "string") continue;
    const trimmed = ref.trim();
    if (trimmed) names.add(trimmed);
  }

  return [...names].sort();
}

/**
 * Collect unique numeric template_id values from canvas node pluginConfig blobs.
 */
export function collectTemplateIdsFromCanvas(
  canvasNodes: Record<string, unknown>[],
): number[] {
  return collectNumericFieldFromCanvas(canvasNodes, "template_id");
}

/**
 * Collect unique numeric git_repository_id values from canvas node
 * pluginConfig blobs.
 */
export function collectGitRepositoryIdsFromCanvas(
  canvasNodes: Record<string, unknown>[],
): number[] {
  return collectNumericFieldFromCanvas(canvasNodes, "git_repository_id");
}

/**
 * Read a numeric id from a pluginConfig value: numbers and numeric strings
 * only. Anything else (booleans, objects, ...) is NaN — `Number(true)` would
 * otherwise read as id 1.
 */
export function toNumericId(raw: unknown): number {
  if (typeof raw === "number") return raw;
  if (typeof raw === "string") return Number(raw);
  return Number.NaN;
}

function collectNumericFieldFromCanvas(
  canvasNodes: Record<string, unknown>[],
  configKey: string,
): number[] {
  const ids = new Set<number>();

  for (const node of canvasNodes) {
    const data = node.data;
    if (typeof data !== "object" || data === null) continue;
    const pluginConfig = (data as Record<string, unknown>).pluginConfig;
    if (typeof pluginConfig !== "object" || pluginConfig === null) continue;
    const raw = (pluginConfig as Record<string, unknown>)[configKey];
    if (raw === null || raw === undefined || raw === "") continue;
    const id = toNumericId(raw);
    if (Number.isInteger(id) && id > 0) ids.add(id);
  }

  return [...ids].sort((a, b) => a - b);
}

/**
 * Collect unique non-empty string values of a given pluginConfig key from
 * canvas nodes — used for the nautobot/mattermost/batfish/pyats
 * `*_source_id` fields.
 */
export function collectSourceIdsFromCanvas(
  canvasNodes: Record<string, unknown>[],
  configKey: string,
): string[] {
  const ids = new Set<string>();

  for (const node of canvasNodes) {
    const data = node.data;
    if (typeof data !== "object" || data === null) continue;
    const pluginConfig = (data as Record<string, unknown>).pluginConfig;
    if (typeof pluginConfig !== "object" || pluginConfig === null) continue;
    const raw = (pluginConfig as Record<string, unknown>)[configKey];
    if (typeof raw !== "string") continue;
    const trimmed = raw.trim();
    if (trimmed) ids.add(trimmed);
  }

  return [...ids].sort();
}

/**
 * Build the export sidecar for credential references resolved against the
 * exporter's visible vault. Unresolved names are emitted as private with a
 * null owner so import forces a remap.
 */
export function buildCredentialExportReferences(
  credentialNames: string[],
  credentials: Credential[],
): WorkflowExportCredentialRef[] {
  return credentialNames.map((name) => {
    const match = credentials.find((credential) => credential.name === name);
    if (!match) {
      return {
        name,
        visibility: "private",
        owner_username: null,
      };
    }
    return {
      name,
      visibility: match.visibility,
      owner_username:
        match.visibility === "global" ? null : (match.owner_username ?? null),
    };
  });
}

/**
 * Build embedded template payloads for every resolved template_id.
 * Missing templates are omitted (stale canvas refs).
 */
export function buildWorkflowExportTemplates(
  templateIds: number[],
  templates: Template[],
): WorkflowExportTemplate[] {
  const byId = new Map(templates.map((template) => [template.id, template]));
  const result: WorkflowExportTemplate[] = [];

  for (const id of templateIds) {
    const template = byId.get(id);
    if (!template) continue;
    result.push({
      id: template.id,
      ...templateToExportPayload(template),
    });
  }

  return result;
}

function pluginConfigOf(node: Record<string, unknown>): Record<string, unknown> | null {
  const data = node.data;
  if (typeof data !== "object" || data === null) return null;
  const config = (data as Record<string, unknown>).pluginConfig;
  return typeof config === "object" && config !== null ? (config as Record<string, unknown>) : null;
}

const NAMED_KINDS = DATABASE_ID_REFERENCE_KINDS.filter((kind) => kind.nameKey);

function hasName(config: Record<string, unknown>, nameKey: string): boolean {
  const name = config[nameKey];
  return typeof name === "string" && name.trim() !== "";
}

/**
 * The config keys (`workflow_id`, `deploy_workflow_id`, `inventory_id`, `connection_id`) of ids the
 * canvas stores without the name of what they point at. Export fetches a list only for these.
 */
export function namedReferenceKeysMissingName(canvasNodes: Record<string, unknown>[]): string[] {
  const keys = new Set<string>();
  for (const node of canvasNodes) {
    const config = pluginConfigOf(node);
    if (!config) continue;
    for (const kind of NAMED_KINDS) {
      const id = toNumericId(config[kind.configKey]);
      if (Number.isInteger(id) && id > 0 && !hasName(config, kind.nameKey as string)) {
        keys.add(kind.configKey);
      }
    }
  }
  return [...keys];
}

/**
 * Deep copy of the canvas in which every id of a named kind carries the target's name. The importer
 * matches by that name, so a file exported from an older canvas matches too. A name the step already
 * stores is kept.
 */
export function fillReferenceNames(
  canvasNodes: Record<string, unknown>[],
  targetsByConfigKey: Record<string, readonly ReferenceTarget[]>,
): Record<string, unknown>[] {
  return canvasNodes.map((node) => {
    const cloned = structuredClone(node) as Record<string, unknown>;
    const config = pluginConfigOf(cloned);
    if (!config) return cloned;
    for (const kind of NAMED_KINDS) {
      const nameKey = kind.nameKey as string;
      const id = toNumericId(config[kind.configKey]);
      if (!Number.isInteger(id) || id <= 0 || hasName(config, nameKey)) continue;
      const target = targetsByConfigKey[kind.configKey]?.find((t) => t.id === id);
      if (target) config[nameKey] = target.name;
    }
    return cloned;
  });
}

/** Name and category of every referenced git repository we know; unknown ids are left out. */
export function buildGitRepositoryExportRefs(
  repositoryIds: readonly number[],
  repositories: readonly { id: number; name: string; category: string }[],
): WorkflowExportGitRepositoryRef[] {
  const byId = new Map(repositories.map((repository) => [repository.id, repository] as const));
  const refs: WorkflowExportGitRepositoryRef[] = [];
  for (const id of repositoryIds) {
    const repository = byId.get(id);
    if (repository) refs.push({ id, name: repository.name, category: repository.category });
  }
  return refs;
}
