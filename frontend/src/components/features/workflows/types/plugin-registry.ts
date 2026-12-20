export interface PluginIOField {
  name: string;
  description: string;
  data_type: string;
  required: boolean;
  default?: unknown;
  example?: unknown;
}

export interface PluginStepOutcome {
  name: string;
}

export interface PluginMetadata {
  configuration_input: PluginIOField[];
}

/** A test on one key of a step's configuration: exactly one of equals / none_of / is_true / is_set. */
export interface PluginCondition {
  config_key: string;
  equals?: string | null;
  none_of?: string[] | null;
  is_true?: boolean | null;
  is_set?: boolean | null;
  /** Stands in for a missing or blank value (the step's own default). */
  default?: unknown;
}

/**
 * Permissions a step needs only for some configurations (a git source instead of the export
 * directory, a push flag, a keyed crypto algorithm). See doc/plans/ENFORCE_RBAC.md.
 */
export interface PluginPermissionRule extends PluginCondition {
  require: string[];
}

/** A step that pushes to the configured branch of a git repository (admin only for sensitive ones). */
export interface PluginGitWrite {
  /** The configuration key that holds the repository id. */
  repository_key: string;
  /** Limits it to the configurations that really write. */
  when?: PluginCondition | null;
}

export interface PluginDefinition {
  id: string;
  name: string;
  overview: string;
  description: string;
  artifact_type: string;
  palette_category?: string | null;
  directory: string;
  enabled: boolean;
  /** False = canvas decoration only (no executor, skipped at runtime). */
  executable?: boolean;
  requires: string[];
  produces: string[];
  consumes: string[];
  requires_parsed: string[];
  produces_parsed: string[];
  outcomes: PluginStepOutcome[];
  metadata: PluginMetadata;
  primary_output?: string;
  /**
   * `resource:action` permissions the user a run acts for must hold, on top of
   * `workflows:execute` (doc/plans/ENFORCE_RBAC.md). Always present from the backend.
   */
  required_permissions?: string[];
  /** Added to `required_permissions` when the step's saved configuration matches a rule. */
  conditional_permissions?: PluginPermissionRule[];
  /** Set on the steps that push to a repository's configured branch. */
  writes_git_repository?: PluginGitWrite | null;
}

export interface PluginListResponse {
  plugins: PluginDefinition[];
}
