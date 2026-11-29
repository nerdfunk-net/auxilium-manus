import {
  DEFAULT_PRIMARY_IPV4_PRIORITY,
  PRIMARY_IPV4_STRATEGIES,
  type PrimaryIpv4Strategy,
} from "./types";

const STRATEGY_KEYS: readonly PrimaryIpv4Strategy[] =
  PRIMARY_IPV4_STRATEGIES.map((strategy) => strategy.key);

const LOGIN_IP_STRATEGY: PrimaryIpv4Strategy = "login_ip_interface";

export interface ParsedPrimaryIpv4Priority {
  /** The order the step runs (and the panel shows). */
  priority: PrimaryIpv4Strategy[];
  /** A saved list the backend rejects: the run fails until the order is saved again. */
  invalid: boolean;
}

function isStrategy(value: string): value is PrimaryIpv4Strategy {
  return STRATEGY_KEYS.includes(value as PrimaryIpv4Strategy);
}

function isPermutation(
  items: readonly string[],
  keys: readonly string[],
): boolean {
  return (
    items.length === keys.length &&
    new Set(items).size === items.length &&
    items.every((item) => keys.includes(item))
  );
}

/**
 * The saved priority order, read like the backend reads it (`executor.py`,
 * `primary_ipv4.upgrade_priority`): entries are trimmed, and an order saved before
 * `login_ip_interface` existed (the other four strategies) gets it appended, so that
 * order still picks the same interface. A missing list is the default; any other list
 * fails the run, so it is shown as the default and flagged `invalid`.
 */
export function parsePrimaryIpv4Priority(
  config: Record<string, unknown>,
): ParsedPrimaryIpv4Priority {
  const raw = config.primary_ipv4_priority;
  if (raw === undefined) {
    return { priority: DEFAULT_PRIMARY_IPV4_PRIORITY, invalid: false };
  }
  if (!Array.isArray(raw)) {
    return { priority: DEFAULT_PRIMARY_IPV4_PRIORITY, invalid: true };
  }
  const items = raw.map((item) => String(item).trim());
  if (isPermutation(items, STRATEGY_KEYS) && items.every(isStrategy)) {
    return { priority: items, invalid: false };
  }
  const legacyKeys = STRATEGY_KEYS.filter((key) => key !== LOGIN_IP_STRATEGY);
  if (isPermutation(items, legacyKeys) && items.every(isStrategy)) {
    return { priority: [...items, LOGIN_IP_STRATEGY], invalid: false };
  }
  return { priority: DEFAULT_PRIMARY_IPV4_PRIORITY, invalid: true };
}
