export interface RegexFlags {
  case_insensitive: boolean;
  multiline: boolean;
  dotall: boolean;
}

export type ContentSource = "running_config" | "startup_config";

export type ReplacementMode = "text" | "rendered_template";

const KNOWN_REPLACEMENT_MODES: readonly string[] = ["text", "rendered_template"];

/** True for a mode the backend accepts (an imported workflow may carry another string). */
export function isKnownReplacementMode(mode: string): mode is ReplacementMode {
  return KNOWN_REPLACEMENT_MODES.includes(mode);
}

export interface ContentReplaceRule {
  id: string;
  pattern: string;
  replacement: string;
  /**
   * "text": `replacement` is used; "rendered_template": the output of an upstream render step.
   * Any other string came from an import: it is kept so the editor can flag it, never rewritten.
   */
  replacement_mode: string;
  source_step_node_id: string;
  parsed_output_key: string;
  regex_flags: RegexFlags;
  replace_all: boolean;
}

export interface UpdateContentConfig {
  content_source: ContentSource;
  replace_rules: ContentReplaceRule[];
  fail_if_no_match: boolean;
}

export const CONTENT_SOURCE_OPTIONS: { value: ContentSource; label: string }[] = [
  { value: "running_config", label: "Running config" },
  { value: "startup_config", label: "Startup config" },
];

export const DEFAULT_REGEX_FLAGS: RegexFlags = {
  case_insensitive: false,
  multiline: false,
  dotall: false,
};

export const DEFAULT_REPLACE_RULE_FIELDS: Omit<ContentReplaceRule, "id"> = {
  pattern: String.raw`ntp server 192\.168\.1\.10`,
  replacement: "ntp server 192.168.178.10",
  replacement_mode: "text",
  source_step_node_id: "",
  parsed_output_key: "",
  regex_flags: DEFAULT_REGEX_FLAGS,
  replace_all: true,
};

export const DEFAULT_UPDATE_CONTENT_CONFIG: UpdateContentConfig = {
  content_source: "running_config",
  replace_rules: [],
  fail_if_no_match: false,
};

const EMPTY_RULES: ContentReplaceRule[] = [];

function parseRegexFlags(raw: unknown): RegexFlags {
  if (!raw || typeof raw !== "object") {
    return DEFAULT_REGEX_FLAGS;
  }
  const flags = raw as Record<string, unknown>;
  return {
    case_insensitive: flags.case_insensitive === true,
    multiline: flags.multiline === true,
    dotall: flags.dotall === true,
  };
}

function parseReplacementMode(raw: unknown): string {
  if (typeof raw !== "string" || !raw.trim()) {
    return "text";
  }
  const normalized = raw.trim().toLowerCase();
  return isKnownReplacementMode(normalized) ? normalized : raw;
}

function parseContentSource(raw: unknown): ContentSource {
  return raw === "startup_config" ? "startup_config" : "running_config";
}

function newRuleId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `rule-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

export function createReplaceRule(
  patch: Partial<Omit<ContentReplaceRule, "id">> = {},
): ContentReplaceRule {
  return {
    id: newRuleId(),
    ...DEFAULT_REPLACE_RULE_FIELDS,
    ...patch,
    regex_flags: {
      ...DEFAULT_REGEX_FLAGS,
      ...(patch.regex_flags ?? {}),
    },
  };
}

function parseReplaceRule(raw: unknown): ContentReplaceRule | null {
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const item = raw as Record<string, unknown>;
  return {
    id: typeof item.id === "string" && item.id.trim() ? item.id.trim() : newRuleId(),
    pattern: typeof item.pattern === "string" ? item.pattern : "",
    replacement: typeof item.replacement === "string" ? item.replacement : "",
    replacement_mode: parseReplacementMode(item.replacement_mode),
    source_step_node_id:
      typeof item.source_step_node_id === "string" ? item.source_step_node_id : "",
    parsed_output_key: typeof item.parsed_output_key === "string" ? item.parsed_output_key : "",
    regex_flags: parseRegexFlags(item.regex_flags),
    replace_all: item.replace_all !== false,
  };
}

export function parseUpdateContentConfig(config: Record<string, unknown>): UpdateContentConfig {
  const replace_rules = Array.isArray(config.replace_rules)
    ? config.replace_rules
        .map(parseReplaceRule)
        .filter((item): item is ContentReplaceRule => item !== null)
    : EMPTY_RULES;
  return {
    content_source: parseContentSource(config.content_source),
    replace_rules,
    fail_if_no_match: config.fail_if_no_match === true,
  };
}

export function buildUpdateContentConfig(
  config: Record<string, unknown>,
  patch: Partial<UpdateContentConfig> = {},
): Record<string, unknown> {
  const current = parseUpdateContentConfig(config);
  const next: UpdateContentConfig = {
    content_source: patch.content_source ?? current.content_source,
    replace_rules: patch.replace_rules ?? current.replace_rules,
    fail_if_no_match: patch.fail_if_no_match ?? current.fail_if_no_match,
  };
  return next as unknown as Record<string, unknown>;
}

/**
 * The rule after picking `nodeId` as its render step. A `parsed_output_key` belongs to its step:
 * a different step brings its own `output_key` (a stale key would find nothing at run time).
 */
export function selectSourceStep(
  rule: ContentReplaceRule,
  nodeId: string,
  steps: readonly { nodeId: string; outputKey?: string }[],
): ContentReplaceRule {
  if (nodeId === rule.source_step_node_id) {
    return rule;
  }
  const step = steps.find((candidate) => candidate.nodeId === nodeId);
  return { ...rule, source_step_node_id: nodeId, parsed_output_key: step?.outputKey ?? "" };
}

export function summarizeReplaceRule(rule: ContentReplaceRule): string {
  const pattern = rule.pattern.trim() || "(empty pattern)";
  if (rule.replacement_mode === "rendered_template") {
    const source = rule.source_step_node_id.trim() || "(no render step)";
    const key = rule.parsed_output_key.trim();
    return `${pattern} → rendered template ${key ? `${source} / ${key}` : source}`;
  }
  const replacement = rule.replacement.trim() || "(empty)";
  return `${pattern} → ${replacement}`;
}
