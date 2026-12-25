import type { ConversationScope } from "@/components/features/ai-assistant/types/ai-assistant";

/** Where this page keeps its chat in the assistant session store. */
export const ASK_THE_NET_SESSION_KEY = "general";

/** Saved conversations of this page are listed under the `general` surface. */
export const ASK_THE_NET_SCOPE: ConversationScope = {
  surface: "general",
  subjectKey: "ask-the-net",
};

/**
 * The permissions that, held alone, make the backend attach tools to Ask the Net; each tool group
 * checks its own on every call. Used only to tell a user that has none of them what to expect.
 *
 * `git.files:read` (config backups) and `netmiko:execute` (device commands, when the operator has
 * switched them on) attach tools only while the user shares run and device content
 * (`ASK_THE_NET_CONTENT_PERMISSIONS`); neither needs Batfish any more (the backend's capability
 * table, decisions D5-a / D5-d). `workflows:execute` alone gives the workflow schedules (released
 * workflows also need `workflow_runs:read`). Not listed on purpose: `reports:write` (only adds to `reports:read`).
 * `sources.nautobot:read` counts only when a Nautobot source is configured (see `data-access.ts`).
 * The DNS tool has no permission (an operator switch), so it is not here either.
 * `backend/tests/unit/test_ask_the_net_data_permissions.py` pins this list to what
 * `build_general_session` really attaches: change them together.
 */
export const ASK_THE_NET_DATA_PERMISSIONS: readonly (readonly [
  string,
  string,
])[] = [
  ["sources.batfish", "query"],
  ["sources.nautobot", "read"],
  ["sources.catalyst_center", "read"],
  ["sources.aci", "read"],
  ["client_data", "read"],
  ["workflow_runs", "read"],
  ["reports", "read"],
  ["workflows", "execute"],
  ["git.files", "read"],
  ["netmiko", "execute"],
];

/** Of the list above, the ones whose tools need the content opt-in (`share_content_data`). */
export const ASK_THE_NET_CONTENT_PERMISSIONS: ReadonlySet<string> = new Set([
  "git.files:read",
  "netmiko:execute",
]);

export const ASK_THE_NET_PLACEHOLDER =
  "Ask about routes, paths, BGP sessions or interfaces…";
