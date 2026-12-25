/** Form state of a report schedule's deliveries and its translation to the API shape. */

import {
  formatRecipients,
  MAX_RECIPIENTS,
  parseRecipients,
} from "@/components/features/reports/utils/recipients";

import type { EmailDelivery, MattermostDelivery } from "../types/report-schedule";

export interface EmailForm {
  enabled: boolean;
  /** `null` until the user types: the report's default recipients apply. */
  recipients: string | null;
  subject: string;
  message: string;
  attachPdf: boolean;
  attachCsv: boolean;
}

export interface MattermostForm {
  enabled: boolean;
  sourceId: string;
  team: string;
  channel: string;
  message: string;
}

const DEFAULT_ANNOUNCEMENT = "Report {report_name} was generated at {generated_at}.";

export function emailForm(stored: EmailDelivery | null): EmailForm {
  return {
    enabled: stored !== null,
    recipients: stored ? formatRecipients(stored.to) : null,
    subject: stored?.subject ?? "",
    message: stored?.message ?? "",
    attachPdf: stored?.attach_pdf ?? true,
    attachCsv: stored?.attach_csv ?? false,
  };
}

export function mattermostForm(stored: MattermostDelivery | null): MattermostForm {
  return {
    enabled: stored !== null,
    sourceId: stored?.mattermost_source_id ?? "",
    team: stored?.team_name ?? "",
    channel: stored?.channel_name ?? "",
    message: stored?.message ?? DEFAULT_ANNOUNCEMENT,
  };
}

export function recipientsProblem(text: string): string | null {
  const parsed = parseRecipients(text);
  if (parsed.invalid.length > 0) return `Not an email address: ${parsed.invalid.join(", ")}`;
  if (parsed.tooMany) return `At most ${MAX_RECIPIENTS} recipients`;
  return null;
}

export function emailPayload(
  form: EmailForm,
  recipientsText: string,
): EmailDelivery | null | { problem: string } {
  if (!form.enabled) return null;
  const problem = recipientsProblem(recipientsText);
  if (problem) return { problem };
  const to = parseRecipients(recipientsText).addresses;
  if (to.length === 0) return { problem: "Enter at least one recipient." };
  return {
    to,
    subject: form.subject.trim() || null,
    message: form.message.trim() || null,
    attach_pdf: form.attachPdf,
    attach_csv: form.attachCsv,
  };
}

export function mattermostPayload(
  form: MattermostForm,
): MattermostDelivery | null | { problem: string } {
  if (!form.enabled) return null;
  const payload = {
    mattermost_source_id: form.sourceId,
    team_name: form.team.trim(),
    channel_name: form.channel.trim(),
    message: form.message.trim(),
  };
  if (Object.values(payload).some((value) => value === "")) {
    return { problem: "Mattermost needs a source, team, channel and message." };
  }
  return payload;
}
