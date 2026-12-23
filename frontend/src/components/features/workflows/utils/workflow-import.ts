import type { Credential } from "@/components/features/settings/credentials/types";
import type {
  Template,
  TemplateListItem,
} from "@/components/features/templates/types";
import { parseTemplateExportPayload } from "@/components/features/templates/utils/template-import";
import { templateExportToCreatePayload } from "@/components/features/templates/utils/template-export";
import { parseWorkflowReports } from "./workflow-reports";

import type { StaticAttributeDef } from "../types/workflow-persistence";
import {
  WORKFLOW_EXPORT_FORMAT,
  type WorkflowExportCredentialRef,
  type WorkflowExportFile,
  type WorkflowExportGitRepositoryRef,
  type WorkflowExportTemplate,
} from "../types/workflow-export";
import {
  collectCredentialReferencesFromCanvas,
  collectSourceIdsFromCanvas,
  toNumericId,
} from "./workflow-export";
import { sanitizeCanvasEdgeRows, sanitizeCanvasNodeRows } from "./canvas-allow-list";
import type { ReferenceKind } from "./workflow-reference-kinds";

export class WorkflowImportParseError extends Error {}

/** Step `kind` -> the Credential.type a step's credential_reference resolves
 * against (see backend/workflow_steps/common/credential_resolver.py and the
 * per-step executors that call it). Unlisted kinds default to "ssh", which
 * matches every step in this table today except the two exceptions below. */
const SHARED_SECRET_STEP_KINDS = new Set(["encrypt-attribute", "decrypt-attribute"]);
const GENERIC_STEP_KINDS = new Set(["add-pyats-testbed"]);

/** `send-webhook` sends its credential to a URL the author chose, so the type follows `auth_type`:
 * basic -> a `generic` credential only (never an `ssh` password), bearer / header -> a `token`
 * credential, none -> the reference is ignored. Mirrors CredentialManager.generic_only / .token. */
export const WEBHOOK_STEP_KIND = "send-webhook";

export function webhookCredentialType(
  pluginConfig: Record<string, unknown>,
): RequiredCredentialType | null {
  const authType = typeof pluginConfig.auth_type === "string" ? pluginConfig.auth_type : "none";
  if (authType === "basic") return "generic_only";
  if (authType === "bearer" || authType === "header") return "token";
  return null;
}

/** Settings a `send-mail` node carried before mail moved to Settings -> Mail. The step ignores
 * them; dropping them on import keeps a stale credential reference from being remapped. */
const LEGACY_SEND_MAIL_KEYS = new Set([
  "credential_reference",
  "security",
  "server",
  "port",
  "sender",
  "from_address",
]);

function isLegacySendMailKey(key: string): boolean {
  return LEGACY_SEND_MAIL_KEYS.has(key) || key.startsWith("smtp_");
}

/** Remove the removed `send-mail` settings from imported canvas nodes (other nodes untouched). */
export function dropLegacySendMailSettings(
  canvasNodes: Record<string, unknown>[],
): Record<string, unknown>[] {
  return canvasNodes.map((node) => {
    const data = node.data;
    if (typeof data !== "object" || data === null) return node;
    const dataRecord = data as Record<string, unknown>;
    if (dataRecord.kind !== "send-mail") return node;
    const pluginConfig = dataRecord.pluginConfig;
    if (typeof pluginConfig !== "object" || pluginConfig === null) return node;
    const cleaned = Object.fromEntries(
      Object.entries(pluginConfig as Record<string, unknown>).filter(
        ([key]) => !isLegacySendMailKey(key),
      ),
    );
    return { ...node, data: { ...dataRecord, pluginConfig: cleaned } };
  });
}

export type RequiredCredentialType =
  | "ssh"
  | "generic"
  | "generic_only"
  | "token"
  | "shared_secret";

export interface CredentialRemapRequirement {
  name: string;
  visibility: WorkflowExportCredentialRef["visibility"] | "unknown";
  owner_username: string | null;
  credentialType: RequiredCredentialType;
  /** A usable credential of this name exists here: it is preselected, the user may still replace it. */
  exists: boolean;
}

export interface SourceRemapRequirement {
  sourceId: string;
  /** The source exists on the target: it is preselected, the user may still replace it. */
  exists: boolean;
}

export type SourceRemapType =
  | "nautobot"
  | "mattermost"
  | "batfish"
  | "pyats"
  | "ttp"
  | "aci"
  | "ise"
  | "agent"
  | "catalyst_center";

export const SOURCE_CONFIG_KEY_BY_TYPE: Record<SourceRemapType, string> = {
  nautobot: "nautobot_source_id",
  mattermost: "mattermost_source_id",
  batfish: "batfish_source_id",
  pyats: "pyats_source_id",
  ttp: "ttp_source_id",
  aci: "aci_source_id",
  ise: "ise_source_id",
  agent: "agent_source_id",
  catalyst_center: "catalyst_center_source_id",
};

export const SOURCE_REMAP_TYPES = Object.keys(SOURCE_CONFIG_KEY_BY_TYPE) as SourceRemapType[];

/**
 * Determine which Credential.type a given credential_reference name must
 * resolve to, based on the kind(s) of step(s) that reference it on the
 * canvas. Falls back to "ssh" when the name isn't used by a step kind with a
 * different resolver, preserving today's default behaviour.
 */
function inferCredentialType(
  canvasNodes: Record<string, unknown>[],
  name: string,
): RequiredCredentialType {
  for (const node of canvasNodes) {
    const data = node.data;
    if (typeof data !== "object" || data === null) continue;
    const dataRecord = data as Record<string, unknown>;
    const pluginConfig = dataRecord.pluginConfig;
    if (typeof pluginConfig !== "object" || pluginConfig === null) continue;
    const ref = (pluginConfig as Record<string, unknown>).credential_reference;
    if (typeof ref !== "string" || ref.trim() !== name) continue;

    const kind = dataRecord.kind;
    if (typeof kind !== "string") continue;
    if (kind === WEBHOOK_STEP_KIND) {
      const webhookType = webhookCredentialType(pluginConfig as Record<string, unknown>);
      if (webhookType) return webhookType;
      continue;
    }
    if (SHARED_SECRET_STEP_KINDS.has(kind)) return "shared_secret";
    if (GENERIC_STEP_KINDS.has(kind)) return "generic";
  }
  return "ssh";
}

const REQUIRED_ARRAY_FIELDS = [
  "canvas_nodes",
  "canvas_edges",
  "canvas_groups",
] as const;

function parseCredentialReferences(
  raw: unknown,
): WorkflowExportCredentialRef[] {
  if (!Array.isArray(raw)) return [];

  const refs: WorkflowExportCredentialRef[] = [];
  for (const item of raw) {
    if (typeof item !== "object" || item === null) continue;
    const record = item as Record<string, unknown>;
    if (typeof record.name !== "string" || !record.name.trim()) continue;
    const visibility = record.visibility === "global" ? "global" : "private";
    const owner_username =
      typeof record.owner_username === "string" ? record.owner_username : null;
    refs.push({
      name: record.name.trim(),
      visibility,
      owner_username: visibility === "global" ? null : owner_username,
    });
  }
  return refs;
}

function parseWorkflowTemplates(raw: unknown): WorkflowExportTemplate[] {
  if (!Array.isArray(raw)) return [];

  const templates: WorkflowExportTemplate[] = [];
  for (const item of raw) {
    if (typeof item !== "object" || item === null) continue;
    const record = item as Record<string, unknown>;
    const id =
      typeof record.id === "number"
        ? record.id
        : Number(record.id);
    if (!Number.isInteger(id) || id <= 0) continue;
    try {
      const payload = parseTemplateExportPayload(record);
      templates.push({ id, ...payload });
    } catch {
      // Skip malformed template entries
    }
  }
  return templates;
}

function parseGitRepositoryRefs(raw: unknown): WorkflowExportGitRepositoryRef[] {
  if (!Array.isArray(raw)) return [];
  const refs: WorkflowExportGitRepositoryRef[] = [];
  for (const item of raw) {
    if (typeof item !== "object" || item === null) continue;
    const record = item as Record<string, unknown>;
    const id = toNumericId(record.id);
    if (!Number.isInteger(id) || id <= 0) continue;
    if (typeof record.name !== "string" || !record.name.trim()) continue;
    refs.push({
      id,
      name: record.name.trim(),
      category: typeof record.category === "string" ? record.category : "",
    });
  }
  return refs;
}

export function parseWorkflowExportFile(raw: unknown): WorkflowExportFile {
  if (typeof raw !== "object" || raw === null) {
    throw new WorkflowImportParseError(
      "File does not contain a valid JSON object.",
    );
  }

  const obj = raw as Record<string, unknown>;

  if (obj.export_format !== WORKFLOW_EXPORT_FORMAT) {
    throw new WorkflowImportParseError(
      "Unrecognized workflow export file. Expected a file exported from this application.",
    );
  }
  if (typeof obj.name !== "string" || obj.name.trim().length === 0) {
    throw new WorkflowImportParseError(
      "Import file is missing a workflow name.",
    );
  }
  for (const field of REQUIRED_ARRAY_FIELDS) {
    if (!Array.isArray(obj[field])) {
      throw new WorkflowImportParseError(
        `Import file is missing or has an invalid "${field}" array.`,
      );
    }
    const entries = obj[field] as unknown[];
    if (
      entries.some(
        (entry) =>
          typeof entry !== "object" || entry === null || Array.isArray(entry),
      )
    ) {
      throw new WorkflowImportParseError(
        `Import file has an invalid entry in the "${field}" array.`,
      );
    }
  }

  return {
    export_format: WORKFLOW_EXPORT_FORMAT,
    exported_at:
      typeof obj.exported_at === "string"
        ? obj.exported_at
        : new Date().toISOString(),
    name: obj.name,
    description: typeof obj.description === "string" ? obj.description : null,
    folder: typeof obj.folder === "string" ? obj.folder : null,
    visibility: obj.visibility === "public" ? "public" : "private",
    // Legacy export files predate wiki notes — default to none.
    notes: typeof obj.notes === "string" ? obj.notes : null,
    canvas_nodes: sanitizeCanvasNodeRows(
      dropLegacySendMailSettings(obj.canvas_nodes as Record<string, unknown>[]),
    ),
    canvas_edges: sanitizeCanvasEdgeRows(obj.canvas_edges as Record<string, unknown>[]),
    canvas_groups: obj.canvas_groups as Record<string, unknown>[],
    // Legacy export files predate static_attributes — default to none rather
    // than rejecting the whole import.
    static_attributes: Array.isArray(obj.static_attributes)
      ? (obj.static_attributes as StaticAttributeDef[])
      : [],
    credential_references: parseCredentialReferences(obj.credential_references),
    templates: parseWorkflowTemplates(obj.templates),
    git_repositories: parseGitRepositoryRefs(obj.git_repositories),
    reports: parseWorkflowReports(obj.reports),
  };
}

function credentialNeedsRemap(
  name: string,
  meta: WorkflowExportCredentialRef | undefined,
  visibleCredentials: Credential[],
  currentUsername: string,
): boolean {
  const hasGlobal = visibleCredentials.some(
    (credential) => credential.name === name && credential.visibility === "global",
  );
  const hasOwnPrivate = visibleCredentials.some(
    (credential) =>
      credential.name === name && credential.visibility === "private",
  );

  // Legacy files, or a file whose sidecar dropped the entry: nothing says who owned it, so only a
  // global credential of that name is offered. A private one is the importer's own, and binding a
  // step to it must be a choice, not a default.
  if (!meta) return !hasGlobal;

  if (meta.visibility === "global") return !hasGlobal;

  // Private: always remap when owner is missing or belongs to another user.
  if (
    meta.owner_username == null ||
    meta.owner_username !== currentUsername
  ) {
    return true;
  }

  // Same-user private: keep only when that private credential still exists.
  return !hasOwnPrivate;
}

/**
 * Every credential name the canvas references, flagged with whether a usable credential of that
 * name exists here (then it is preselected). A private credential of another user never counts.
 */
export function buildCredentialRemapRequirements(
  exportMeta: WorkflowExportCredentialRef[],
  canvasNodes: Record<string, unknown>[],
  visibleCredentials: Credential[],
  currentUsername: string,
): CredentialRemapRequirement[] {
  const metaByName = new Map(
    exportMeta.map((ref) => [ref.name, ref] as const),
  );
  const canvasNames = collectCredentialReferencesFromCanvas(canvasNodes);
  const requirements: CredentialRemapRequirement[] = [];

  for (const name of canvasNames) {
    const meta = metaByName.get(name);
    const exists = !credentialNeedsRemap(name, meta, visibleCredentials, currentUsername);
    requirements.push({
      name,
      visibility: meta?.visibility ?? "unknown",
      owner_username: meta?.owner_username ?? null,
      credentialType: inferCredentialType(canvasNodes, name),
      exists,
    });
  }

  return requirements;
}

/**
 * Every canvas-referenced source id of one `*_source_id` key, flagged with whether the target has a
 * source of that id. Existing ones are shown preselected; missing ones need a replacement.
 */
export function buildSourceRemapRequirements(
  canvasNodes: Record<string, unknown>[],
  configKey: string,
  availableSourceIds: string[],
): SourceRemapRequirement[] {
  const available = new Set(availableSourceIds);
  return collectSourceIdsFromCanvas(canvasNodes, configKey).map((sourceId) => ({
    sourceId,
    exists: available.has(sourceId),
  }));
}

/**
 * Return a deep-copied canvas with a flat string pluginConfig field
 * rewritten according to remap (old value → new value). Entries mapping to
 * the same value are no-ops; empty target clears the field. Used for
 * credential_reference and every `*_source_id` field.
 */
export function applyStringFieldRemap(
  canvasNodes: Record<string, unknown>[],
  configKey: string,
  remap: ReadonlyMap<string, string>,
): Record<string, unknown>[] {
  if (remap.size === 0) {
    return canvasNodes.map((node) => structuredClone(node));
  }

  return canvasNodes.map((node) => {
    const cloned = structuredClone(node) as Record<string, unknown>;
    const data = cloned.data;
    if (typeof data !== "object" || data === null) return cloned;

    const dataRecord = data as Record<string, unknown>;
    const pluginConfig = dataRecord.pluginConfig;
    if (typeof pluginConfig !== "object" || pluginConfig === null) {
      return cloned;
    }

    const config = pluginConfig as Record<string, unknown>;
    const ref = config[configKey];
    if (typeof ref !== "string") return cloned;

    const trimmed = ref.trim();
    if (!remap.has(trimmed)) return cloned;

    config[configKey] = remap.get(trimmed) ?? "";
    return cloned;
  });
}

/** An object of the target system an imported id can point at. */
export interface ReferenceTarget {
  id: number;
  name: string;
  /** Git repositories only: the category, so a same-named repository of another category is not suggested. */
  category?: string;
}

export interface DatabaseIdRemapRequirement {
  /** The id in the file (an id of the source system). */
  id: number;
  /** The name the file carries next to the id, if any. */
  name: string | null;
  /** The target whose name equals `name`, when exactly one does. */
  suggestedId: number | null;
}

function pluginConfigOf(node: Record<string, unknown>): Record<string, unknown> | null {
  const data = node.data;
  if (typeof data !== "object" || data === null) return null;
  const pluginConfig = (data as Record<string, unknown>).pluginConfig;
  if (typeof pluginConfig !== "object" || pluginConfig === null) return null;
  return pluginConfig as Record<string, unknown>;
}

/**
 * Every id of `kind` in the canvas, to be confirmed by the user. Unlike the git and source
 * checks this never filters by "exists on the target": a database id is a counter, so the same
 * number can be a different object there. A target whose name equals the exported name is
 * suggested (preselected in the dialog), never applied silently.
 */
export function buildDatabaseIdRemapRequirements(
  canvasNodes: Record<string, unknown>[],
  kind: ReferenceKind,
  targets: ReferenceTarget[],
  /** Names for ids whose step stores none (the export's git repository list). */
  fallbackNames: ReadonlyMap<number, string> = new Map(),
): DatabaseIdRemapRequirement[] {
  const found = new Map<number, string | null>();
  for (const node of canvasNodes) {
    const config = pluginConfigOf(node);
    if (!config) continue;
    const raw = config[kind.configKey];
    if (raw === null || raw === undefined || raw === "") continue;
    const id = toNumericId(raw);
    if (!Number.isInteger(id) || id <= 0) continue;
    const rawName = kind.nameKey ? config[kind.nameKey] : undefined;
    const name =
      typeof rawName === "string" && rawName.trim() ? rawName.trim() : (fallbackNames.get(id) ?? null);
    if (!found.has(id) || found.get(id) === null) found.set(id, name);
  }

  return [...found.entries()]
    .sort(([a], [b]) => a - b)
    .map(([id, name]) => {
      const matches = name === null ? [] : targets.filter((target) => target.name === name);
      return { id, name, suggestedId: matches.length === 1 ? matches[0].id : null };
    });
}

/**
 * Rewrite `kind`'s id (and its companion name) in a deep copy of the canvas. A target of `null`
 * means "leave empty, set later": the id becomes null and the name empty.
 */
export function applyDatabaseIdRemap(
  canvasNodes: Record<string, unknown>[],
  kind: ReferenceKind,
  remap: ReadonlyMap<number, ReferenceTarget | null>,
): Record<string, unknown>[] {
  return canvasNodes.map((node) => {
    const cloned = structuredClone(node) as Record<string, unknown>;
    const config = pluginConfigOf(cloned);
    if (!config) return cloned;
    const raw = config[kind.configKey];
    if (raw === null || raw === undefined || raw === "") return cloned;
    const oldId = toNumericId(raw);
    if (!Number.isInteger(oldId) || !remap.has(oldId)) return cloned;
    const target = remap.get(oldId) ?? null;
    config[kind.configKey] = target ? target.id : null;
    if (kind.nameKey) config[kind.nameKey] = target ? target.name : "";
    return cloned;
  });
}

export interface ResolveWorkflowTemplatesOptions {
  exportedTemplates: WorkflowExportTemplate[];
  existingTemplates: TemplateListItem[];
  createTemplate: (
    payload: ReturnType<typeof templateExportToCreatePayload>,
  ) => Promise<Template>;
}

/**
 * Match exported templates by name. Reuse existing IDs when the name exists;
 * otherwise create the template. Returns a map of export id → local id.
 */
export async function resolveWorkflowTemplatesOnImport({
  exportedTemplates,
  existingTemplates,
  createTemplate,
}: ResolveWorkflowTemplatesOptions): Promise<Map<number, number>> {
  const existingByName = new Map(
    existingTemplates.map((template) => [template.name, template.id] as const),
  );
  const idRemap = new Map<number, number>();

  for (const exported of exportedTemplates) {
    const existingId = existingByName.get(exported.name);
    if (existingId !== undefined) {
      idRemap.set(exported.id, existingId);
      continue;
    }

    const created = await createTemplate(
      templateExportToCreatePayload(exported),
    );
    existingByName.set(created.name, created.id);
    idRemap.set(exported.id, created.id);
  }

  return idRemap;
}

export { collectCredentialReferencesFromCanvas };
