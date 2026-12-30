import type { AutoLayoutStrategy } from "@/components/features/workflows/utils/auto-layout";
import type { ReportSection } from "@/components/features/reports/types/report-definition";
import type { ReportQuerySpec } from "@/components/features/reports/types/report-query";

import type {
  AssistantContext,
  AssistantProposal,
  CommandParser,
  ConfigDownloadProposal,
  ReportRunSection,
  WorkflowChanges,
  WorkflowProposalWarning,
  WorkflowRunDevice,
} from "../types/ai-assistant";
import { canvasFingerprint } from "./canvas-fingerprint";
import { fieldLabel, parseCompareProposal } from "./compare-result";
import { filterTreeFingerprint } from "./filter-tree-fingerprint";
import { parseProposedConditionTree } from "./parse-condition-tree";
import { parseDiagramProposal } from "./diagram";
import { parsePortPanelProposal } from "./port-panel";
import { parseTopologyProposal } from "./topology";
import { RESULT_HANDLE } from "./result-handle";

/** The `proposal` SSE payload as the server sends it: every field may be missing or mistyped. */
export interface ProposalPayload {
  kind?: string;
  parser?: string;
  content?: string;
  notes?: string;
  base_notes?: string;
  workflow_id?: number;
  summary?: string;
  warnings?: unknown[];
  canvas_nodes?: Record<string, unknown>[];
  canvas_edges?: Record<string, unknown>[];
  canvas_groups?: Record<string, unknown>[];
  static_attributes?: Record<string, unknown>[];
  changes?: WorkflowChanges;
  layout?: unknown;
  query?: ReportQuerySpec;
  name?: string;
  description?: string | null;
  sections?: ReportSection[];
  report_id?: number;
  section_id?: string;
  section_title?: string;
  text?: string;
  tree?: unknown;
  total_count?: number | null;
  token?: unknown;
  expires_at?: unknown;
  device?: unknown;
  commands?: unknown;
  driver_known?: unknown;
  driver_choices?: unknown;
  workflow?: unknown;
  inputs?: unknown;
  devices?: unknown;
  credential_inputs?: unknown;
  template?: unknown;
}

interface ParsedDeviceCommand {
  token: string;
  expiresAt: number;
  device: { id: string; name: string; host: string; platform: string | null };
  commands: string[];
  parser: CommandParser;
  driverKnown: boolean;
  driverChoices: string[];
}

interface ParsedWorkflowRun {
  token: string;
  expiresAt: number;
  workflow: { id: number; name: string };
  inputs: Record<string, string | number | boolean>;
  devices: WorkflowRunDevice[];
  credentialInputs: string[];
  driverChoices: string[];
}

interface ParsedReportRun {
  token: string;
  expiresAt: number;
  name: string;
  description: string | null;
  template: { id: number; name: string } | null;
  sections: ReportRunSection[];
}

function parseReportSection(raw: unknown): ReportRunSection | null {
  const entry = raw as Record<string, unknown> | null;
  if (
    !entry ||
    typeof entry.id !== "string" ||
    typeof entry.title !== "string" ||
    typeof entry.source !== "string" ||
    typeof entry.dataset !== "string" ||
    typeof entry.presentation !== "string"
  ) {
    return null;
  }
  return {
    id: entry.id,
    title: entry.title,
    source: entry.source,
    dataset: entry.dataset,
    presentation: entry.presentation,
  };
}

/** The report payload, or null when anything the card needs is missing or mistyped. */
function parseReportRun(payload: ProposalPayload): ParsedReportRun | null {
  const {
    token,
    expires_at: expiresAt,
    name,
    description,
    template,
    sections,
  } = payload;
  if (
    typeof token !== "string" ||
    !token ||
    typeof expiresAt !== "number" ||
    typeof name !== "string" ||
    !Array.isArray(sections) ||
    sections.length === 0
  ) {
    return null;
  }
  if (description != null && typeof description !== "string") {
    return null;
  }
  let parsedTemplate: { id: number; name: string } | null = null;
  if (template != null) {
    const entry = template as Record<string, unknown>;
    if (typeof entry.id !== "number" || typeof entry.name !== "string") {
      return null;
    }
    parsedTemplate = { id: entry.id, name: entry.name };
  }
  const parsedSections: ReportRunSection[] = [];
  for (const raw of sections) {
    const section = parseReportSection(raw);
    if (!section) {
      return null;
    }
    parsedSections.push(section);
  }
  return {
    token,
    expiresAt,
    name,
    description: description ?? null,
    template: parsedTemplate,
    sections: parsedSections,
  };
}

function isStringList(value: unknown): value is string[] {
  return (
    Array.isArray(value) && value.every((item) => typeof item === "string")
  );
}

/** The workflow-run payload, or null when anything the card needs is missing or mistyped. */
function parseWorkflowRun(payload: ProposalPayload): ParsedWorkflowRun | null {
  const {
    token,
    expires_at: expiresAt,
    workflow,
    inputs,
    devices,
    credential_inputs: credentialInputs,
    driver_choices: driverChoices,
  } = payload;
  if (typeof token !== "string" || !token || typeof expiresAt !== "number") {
    return null;
  }
  if (typeof workflow !== "object" || workflow === null) {
    return null;
  }
  const { id, name } = workflow as Record<string, unknown>;
  if (typeof id !== "number" || typeof name !== "string") {
    return null;
  }
  if (typeof inputs !== "object" || inputs === null || Array.isArray(inputs)) {
    return null;
  }
  const parsedInputs: Record<string, string | number | boolean> = {};
  for (const [key, value] of Object.entries(inputs)) {
    if (
      typeof value !== "string" &&
      typeof value !== "number" &&
      typeof value !== "boolean"
    ) {
      return null;
    }
    parsedInputs[key] = value;
  }
  if (!Array.isArray(devices)) {
    return null;
  }
  const parsedDevices: WorkflowRunDevice[] = [];
  for (const device of devices) {
    const entry = device as Record<string, unknown> | null;
    if (
      !entry ||
      typeof entry.name !== "string" ||
      typeof entry.ip !== "string" ||
      typeof entry.in_inventory !== "boolean"
    ) {
      return null;
    }
    parsedDevices.push({
      name: entry.name,
      ip: entry.ip,
      inInventory: entry.in_inventory,
    });
  }
  if (!isStringList(credentialInputs) || !isStringList(driverChoices)) {
    return null;
  }
  return {
    token,
    expiresAt,
    workflow: { id, name },
    inputs: parsedInputs,
    devices: parsedDevices,
    credentialInputs,
    driverChoices,
  };
}

type ParsedConfigDownload = Omit<
  ConfigDownloadProposal,
  "kind" | "summary" | "state"
>;

/** The config-download payload, or null when anything the card needs is missing or mistyped. */
function parseConfigDownload(
  payload: ProposalPayload,
): ParsedConfigDownload | null {
  const {
    handle,
    device,
    config_kind: configKind,
    repository,
    committed_at: committedAt,
    size_chars: sizeChars,
    line_count: lineCount,
    partial,
  } = payload as Record<string, unknown>;
  if (
    typeof handle !== "string" ||
    !RESULT_HANDLE.test(handle) ||
    typeof device !== "string" ||
    typeof sizeChars !== "number" ||
    typeof lineCount !== "number"
  ) {
    return null;
  }
  return {
    handle,
    device,
    configKind: typeof configKind === "string" ? configKind : "",
    repository: typeof repository === "string" ? repository : "",
    committedAt: typeof committedAt === "string" ? committedAt : null,
    sizeChars,
    lineCount,
    partial: partial === true,
  };
}

/** The device-command payload, or null when anything the card needs is missing or mistyped. */
function parseDeviceCommand(
  payload: ProposalPayload,
): ParsedDeviceCommand | null {
  const { token, expires_at: expiresAt, device, commands } = payload;
  if (typeof token !== "string" || !token || typeof expiresAt !== "number") {
    return null;
  }
  if (typeof device !== "object" || device === null) {
    return null;
  }
  const { id, name, host, platform } = device as Record<string, unknown>;
  if (
    typeof id !== "string" ||
    typeof name !== "string" ||
    typeof host !== "string"
  ) {
    return null;
  }
  if (
    !Array.isArray(commands) ||
    commands.length === 0 ||
    !commands.every((command): command is string => typeof command === "string")
  ) {
    return null;
  }
  const choices = payload.driver_choices;
  return {
    token,
    expiresAt,
    device: {
      id,
      name,
      host,
      platform: typeof platform === "string" ? platform : null,
    },
    commands,
    // Anything but a known parser is shown as "none": the card never invents a parser.
    parser:
      payload.parser === "textfsm" || payload.parser === "genie"
        ? payload.parser
        : "none",
    // Unknown unless the server says it is known: the card then asks the user, never guesses.
    driverKnown: payload.driver_known === true,
    driverChoices:
      Array.isArray(choices) && choices.every((c) => typeof c === "string")
        ? (choices as string[])
        : [],
  };
}

// -- one table: every proposal kind through one parser (AT10-02, AT10-03) -------------------------

/** The result of reading a `proposal` event: the card, or the line the user is shown instead. */
export type ProposalParse =
  { ok: true; proposal: AssistantProposal } | { ok: false; error: string };

type Parser = (
  payload: ProposalPayload,
  context: AssistantContext | undefined,
) => AssistantProposal | null;

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Text when present; `null` for a mistyped value, `""` when it is missing. */
function textOrEmpty(value: unknown): string | null {
  if (value === undefined || value === null) {
    return "";
  }
  return typeof value === "string" ? value : null;
}

/** A list of text when present (missing is empty); `null` for anything else. */
function stringListOrEmpty(value: unknown): string[] | null {
  if (value === undefined || value === null) {
    return [];
  }
  return isStringList(value) ? value : null;
}

function isObjectList(value: unknown): value is Record<string, unknown>[] {
  return Array.isArray(value) && value.every(isObject);
}

/** A list of objects when present (missing is empty); `null` for anything else. */
function objectListOrEmpty(value: unknown): Record<string, unknown>[] | null {
  if (value === undefined || value === null) {
    return [];
  }
  return isObjectList(value) ? value : null;
}

const CHANGE_LISTS = [
  "nodes_added",
  "nodes_removed",
  "nodes_changed",
  "edges_added",
  "edges_removed",
] as const;

function parseTemplate(
  payload: ProposalPayload,
  context: AssistantContext | undefined,
): AssistantProposal | null {
  const summary = textOrEmpty(payload.summary);
  const warnings = stringListOrEmpty(payload.warnings);
  if (typeof payload.content !== "string" || summary === null || !warnings) {
    return null;
  }
  return {
    kind: "template",
    content: payload.content,
    summary,
    warnings,
    baseContent: context?.surface === "template_editor" ? context.content : "",
    state: "pending",
  };
}

function parseWorkflowNotes(
  payload: ProposalPayload,
): AssistantProposal | null {
  const summary = textOrEmpty(payload.summary);
  const baseNotes = textOrEmpty(payload.base_notes);
  const warnings = stringListOrEmpty(payload.warnings);
  if (
    typeof payload.notes !== "string" ||
    typeof payload.workflow_id !== "number" ||
    summary === null ||
    baseNotes === null ||
    !warnings
  ) {
    return null;
  }
  return {
    kind: "workflow_notes",
    workflowId: payload.workflow_id,
    summary,
    notes: payload.notes,
    baseNotes,
    warnings,
    state: "pending",
  };
}

function parseDeviceCommandProposal(
  payload: ProposalPayload,
): AssistantProposal | null {
  const parsed = parseDeviceCommand(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "device_command",
    summary: `${parsed.commands.join("; ")} on ${parsed.device.name}`,
    ...parsed,
    state: "pending",
  };
}

function parseConfigDownloadProposal(
  payload: ProposalPayload,
): AssistantProposal | null {
  const parsed = parseConfigDownload(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "config_download",
    summary: `Download ${parsed.configKind} config of ${parsed.device}`,
    ...parsed,
    state: "pending",
  };
}

function parseCompareResultProposal(
  payload: ProposalPayload,
): AssistantProposal | null {
  const parsed = parseCompareProposal(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "compare_result",
    summary: `Compare ${parsed.file} with the ${fieldLabel(parsed.nautobotField)} in Nautobot`,
    ...parsed,
    state: "pending",
  };
}

function parsePortPanel(payload: ProposalPayload): AssistantProposal | null {
  const parsed = parsePortPanelProposal(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "port_panel",
    summary: `Ports of ${parsed.device || "a device"}`,
    ...parsed,
    state: "pending",
  };
}

function parseTopology(payload: ProposalPayload): AssistantProposal | null {
  const parsed = parseTopologyProposal(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "topology",
    summary: `Topology: ${parsed.title}`,
    ...parsed,
    state: "pending",
  };
}

function parseDiagram(payload: ProposalPayload): AssistantProposal | null {
  const parsed = parseDiagramProposal(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "diagram",
    summary: `Flowchart: ${parsed.title}`,
    ...parsed,
    state: "pending",
  };
}

function parseWorkflowRunProposal(
  payload: ProposalPayload,
): AssistantProposal | null {
  const parsed = parseWorkflowRun(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "workflow_run",
    summary: `Run ${parsed.workflow.name}`,
    ...parsed,
    state: "pending",
  };
}

function parseReportRunProposal(
  payload: ProposalPayload,
): AssistantProposal | null {
  const parsed = parseReportRun(payload);
  if (!parsed) {
    return null;
  }
  return {
    kind: "report_run",
    summary: `Generate ${parsed.name}`,
    ...parsed,
    state: "pending",
  };
}

function parseInventory(
  payload: ProposalPayload,
  context: AssistantContext | undefined,
): AssistantProposal | null {
  const tree = parseProposedConditionTree(payload.tree);
  const summary = textOrEmpty(payload.summary);
  const warnings = stringListOrEmpty(payload.warnings);
  if (!tree || summary === null || !warnings) {
    return null;
  }
  return {
    kind: "inventory",
    summary,
    tree,
    totalCount:
      typeof payload.total_count === "number" ? payload.total_count : null,
    warnings,
    baseFingerprint:
      context?.surface === "inventory" && context.filter_tree
        ? filterTreeFingerprint(context.filter_tree)
        : "",
    state: "pending",
  };
}

function parseQuery(payload: ProposalPayload): AssistantProposal | null {
  const summary = textOrEmpty(payload.summary);
  if (!isObject(payload.query) || summary === null) {
    return null;
  }
  return {
    kind: "query",
    summary,
    query: payload.query as unknown as ReportQuerySpec,
    state: "pending",
  };
}

function parseReportOutline(
  payload: ProposalPayload,
): AssistantProposal | null {
  const summary = textOrEmpty(payload.summary);
  const description = textOrEmpty(payload.description);
  if (
    typeof payload.name !== "string" ||
    !isObjectList(payload.sections) ||
    summary === null ||
    description === null
  ) {
    return null;
  }
  return {
    kind: "report_outline",
    summary,
    name: payload.name,
    description: payload.description ?? null,
    sections: payload.sections as unknown as ReportSection[],
    state: "pending",
  };
}

function parseSectionText(payload: ProposalPayload): AssistantProposal | null {
  const summary = textOrEmpty(payload.summary);
  const sectionTitle = textOrEmpty(payload.section_title);
  if (
    typeof payload.report_id !== "number" ||
    typeof payload.section_id !== "string" ||
    typeof payload.text !== "string" ||
    summary === null ||
    sectionTitle === null
  ) {
    return null;
  }
  return {
    kind: "section_text",
    summary,
    reportId: payload.report_id,
    sectionId: payload.section_id,
    sectionTitle: sectionTitle || payload.section_id,
    text: payload.text,
    state: "pending",
  };
}

function isWarningList(value: unknown): value is WorkflowProposalWarning[] {
  return (
    Array.isArray(value) &&
    value.every(
      (item) =>
        isObject(item) &&
        typeof item.code === "string" &&
        typeof item.message === "string" &&
        (item.node_id === null || typeof item.node_id === "string"),
    )
  );
}

const LAYOUTS: readonly unknown[] = ["top-down", "bottom-up", "snake", "auto"];

const isLayout = (value: unknown): value is AutoLayoutStrategy => LAYOUTS.includes(value);

function parseWorkflow(
  payload: ProposalPayload,
  context: AssistantContext | undefined,
): AssistantProposal | null {
  const { changes } = payload;
  const summary = textOrEmpty(payload.summary);
  const nodes = isObjectList(payload.canvas_nodes)
    ? payload.canvas_nodes
    : null;
  const edges = objectListOrEmpty(payload.canvas_edges);
  const groups = objectListOrEmpty(payload.canvas_groups);
  const attributes = objectListOrEmpty(payload.static_attributes);
  const warnings = payload.warnings ?? [];
  if (
    !nodes ||
    !edges ||
    !groups ||
    !attributes ||
    summary === null ||
    !isObject(changes) ||
    !CHANGE_LISTS.every((key) => Array.isArray(changes[key])) ||
    !isWarningList(warnings)
  ) {
    return null;
  }
  return {
    kind: "workflow",
    summary,
    layout: isLayout(payload.layout) ? payload.layout : undefined,
    canvas_nodes: nodes,
    canvas_edges: edges,
    canvas_groups: groups,
    static_attributes: attributes,
    changes: changes as unknown as WorkflowChanges,
    warnings,
    baseFingerprint:
      context?.surface === "workflow_editor"
        ? canvasFingerprint(context.canvas_nodes, context.canvas_edges)
        : "",
    state: "pending",
  };
}

const PARSERS: Record<AssistantProposal["kind"], Parser> = {
  template: parseTemplate,
  workflow: parseWorkflow,
  workflow_notes: parseWorkflowNotes,
  query: parseQuery,
  report_outline: parseReportOutline,
  section_text: parseSectionText,
  inventory: parseInventory,
  device_command: parseDeviceCommandProposal,
  config_download: parseConfigDownloadProposal,
  compare_result: parseCompareResultProposal,
  port_panel: parsePortPanel,
  diagram: parseDiagram,
  topology: parseTopology,
  workflow_run: parseWorkflowRunProposal,
  report_run: parseReportRunProposal,
};

/** What a card that cannot be read is called in the line shown instead of it. */
const KIND_NOUNS: Record<AssistantProposal["kind"], string> = {
  template: "a template",
  workflow: "a workflow change",
  workflow_notes: "workflow notes",
  query: "a report query",
  report_outline: "a report outline",
  section_text: "report section text",
  inventory: "an inventory filter",
  device_command: "a device command",
  config_download: "a config download",
  compare_result: "a file comparison",
  port_panel: "a port panel",
  diagram: "a diagram",
  topology: "a topology diagram",
  workflow_run: "a workflow run",
  report_run: "a report",
};

const UNKNOWN_KIND_ERROR = "The assistant sent a card this page does not know.";

export function isProposalKind(
  kind: unknown,
): kind is AssistantProposal["kind"] {
  return typeof kind === "string" && Object.hasOwn(PARSERS, kind);
}

/**
 * Reads one `proposal` event. Every kind goes through its parser, and a card that cannot be read
 * (or whose kind this page does not know) is an error line, never a silent drop: the model has
 * already told the user that a card was shown (D8-g).
 */
export function parseProposal(
  payload: ProposalPayload,
  context: AssistantContext | undefined,
): ProposalParse {
  const kind = payload.kind;
  if (!isProposalKind(kind)) {
    return { ok: false, error: UNKNOWN_KIND_ERROR };
  }
  const proposal = PARSERS[kind](payload, context);
  return proposal
    ? { ok: true, proposal }
    : {
        ok: false,
        error: `The assistant sent ${KIND_NOUNS[kind]} that could not be read.`,
      };
}
