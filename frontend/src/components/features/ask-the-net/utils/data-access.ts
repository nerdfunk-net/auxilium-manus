import type { AuthUser } from "@/lib/auth";
import { hasPermission } from "@/lib/permissions";

import {
  ASK_THE_NET_CONTENT_PERMISSIONS,
  ASK_THE_NET_DATA_PERMISSIONS,
} from "../constants/ask-the-net";

/**
 * Whether the user holds a permission that gives Ask the Net something to read.
 *
 * `sources.nautobot:read` counts only when a Nautobot source is configured: without one the backend
 * attaches no Nautobot tools (the `nautobot` entry of `general_capabilities.py`). Config backups and
 * device commands count only while the user shares content (`contentShared`). A value that is
 * `undefined` is not known yet (loading, or the request failed): the user is then given the benefit
 * of the doubt, so the note never flashes up and never rests on a failed request.
 */
export function hasAskTheNetData(
  user: AuthUser | null,
  nautobotConfigured: boolean | undefined,
  contentShared?: boolean,
): boolean {
  return ASK_THE_NET_DATA_PERMISSIONS.some(([resource, action]) => {
    if (!hasPermission(user, resource, action)) {
      return false;
    }
    if (ASK_THE_NET_CONTENT_PERMISSIONS.has(`${resource}:${action}`)) {
      return contentShared !== false;
    }
    return resource === "sources.nautobot"
      ? nautobotConfigured !== false
      : true;
  });
}
