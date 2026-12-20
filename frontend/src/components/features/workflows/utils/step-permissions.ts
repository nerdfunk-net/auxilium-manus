import type { PluginDefinition, PluginPermissionRule } from "../types/plugin-registry";
import type { PaletteGroup } from "./step-catalog";

/**
 * The permissions a step always needs that the user does not hold, in the order the registry
 * declares them. UX only: the server checks again on save, on run start and before every step
 * (doc/plans/ENFORCE_RBAC.md). What depends on a step's configuration
 * (`conditional_permissions`) is not evaluated here: a new step has no configuration yet.
 */
export function missingRequiredPermissions(
  held: readonly string[],
  plugin: Pick<PluginDefinition, "required_permissions">,
): string[] {
  return (plugin.required_permissions ?? []).filter((permission) => !held.includes(permission));
}

/** The groups with each item marked by the permissions its user lacks. Returns new objects. */
export function withMissingPermissions(
  groups: PaletteGroup[],
  plugins: PluginDefinition[],
  held: readonly string[],
): PaletteGroup[] {
  const byId = new Map(plugins.map((plugin) => [plugin.id, plugin]));
  return groups.map((group) => ({
    ...group,
    items: group.items.map((item) => {
      const plugin = byId.get(item.kind);
      return { ...item, missingPermissions: plugin ? missingRequiredPermissions(held, plugin) : [] };
    }),
  }));
}

function describeCondition(rule: PluginPermissionRule): string {
  if (rule.equals != null) return `${rule.config_key} is ${rule.equals}`;
  if (rule.none_of != null) return `${rule.config_key} is not ${rule.none_of.join(" or ")}`;
  if (rule.is_true) return `${rule.config_key} is on`;
  return `${rule.config_key} is set`;
}

/** `git.files:read when source is git`: one conditional rule, in words. */
export function describePermissionRule(rule: PluginPermissionRule): string {
  return `${rule.require.join(", ")} when ${describeCondition(rule)}`;
}
