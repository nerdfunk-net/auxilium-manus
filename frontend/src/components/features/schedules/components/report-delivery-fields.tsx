"use client";

import { useCallback, useMemo } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useMattermostSourcesQuery } from "@/hooks/queries/use-mattermost-sources-query";

import type { EmailForm, MattermostForm } from "../utils/report-delivery";

interface EmailFieldsProps {
  value: EmailForm;
  /** Shown while the user has not typed any recipient. */
  suggestedRecipients: string;
  problem: string | null;
  onChange: (next: EmailForm) => void;
}

export function EmailFields({ value, suggestedRecipients, problem, onChange }: EmailFieldsProps) {
  const patch = useCallback(
    (partial: Partial<EmailForm>) => onChange({ ...value, ...partial }),
    [value, onChange],
  );
  return (
    <section className="space-y-3 rounded-md border px-3 py-3">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor="report-email">Send by email</Label>
        <Switch
          id="report-email"
          checked={value.enabled}
          onCheckedChange={(enabled) => patch({ enabled })}
        />
      </div>
      {value.enabled ? (
        <>
          <div className="space-y-1.5">
            <Label htmlFor="report-recipients">Recipients</Label>
            <Textarea
              id="report-recipients"
              rows={2}
              placeholder="one address per line, or separated by commas"
              value={value.recipients ?? suggestedRecipients}
              onChange={(event) => patch({ recipients: event.target.value })}
            />
            {problem ? <p className="text-xs text-destructive">{problem}</p> : null}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="report-subject">Subject (optional)</Label>
            <Input
              id="report-subject"
              maxLength={200}
              value={value.subject}
              onChange={(event) => patch({ subject: event.target.value })}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="report-note">Note above the report (optional)</Label>
            <Textarea
              id="report-note"
              rows={2}
              maxLength={2000}
              value={value.message}
              onChange={(event) => patch({ message: event.target.value })}
            />
          </div>
          <div className="flex gap-6">
            <Label className="flex items-center gap-2 text-sm font-normal">
              <Checkbox
                checked={value.attachPdf}
                onCheckedChange={(checked) => patch({ attachPdf: checked === true })}
              />
              Attach PDF
            </Label>
            <Label className="flex items-center gap-2 text-sm font-normal">
              <Checkbox
                checked={value.attachCsv}
                onCheckedChange={(checked) => patch({ attachCsv: checked === true })}
              />
              Attach CSV
            </Label>
          </div>
        </>
      ) : null}
    </section>
  );
}

interface MattermostFieldsProps {
  value: MattermostForm;
  onChange: (next: MattermostForm) => void;
}

export function MattermostFields({ value, onChange }: MattermostFieldsProps) {
  const { data } = useMattermostSourcesQuery({ enabled: value.enabled });
  const sources = useMemo(() => data?.sources ?? [], [data]);
  const patch = useCallback(
    (partial: Partial<MattermostForm>) => onChange({ ...value, ...partial }),
    [value, onChange],
  );
  return (
    <section className="space-y-3 rounded-md border px-3 py-3">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor="report-mattermost">Announce in Mattermost</Label>
        <Switch
          id="report-mattermost"
          checked={value.enabled}
          onCheckedChange={(enabled) => patch({ enabled })}
        />
      </div>
      {value.enabled ? (
        <>
          <p className="text-xs text-muted-foreground">
            Only the message is posted, never the report.
          </p>
          <div className="space-y-1.5">
            <Label>Mattermost source</Label>
            <Select value={value.sourceId} onValueChange={(sourceId) => patch({ sourceId })}>
              <SelectTrigger aria-label="Mattermost source">
                <SelectValue placeholder="Select a source" />
              </SelectTrigger>
              <SelectContent>
                {sources.map((source) => (
                  <SelectItem key={source.source_id} value={source.source_id}>
                    {source.source_id}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="report-team">Team</Label>
              <Input
                id="report-team"
                value={value.team}
                onChange={(event) => patch({ team: event.target.value })}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="report-channel">Channel</Label>
              <Input
                id="report-channel"
                value={value.channel}
                onChange={(event) => patch({ channel: event.target.value })}
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="report-message">Message</Label>
            <Textarea
              id="report-message"
              rows={2}
              maxLength={4000}
              value={value.message}
              onChange={(event) => patch({ message: event.target.value })}
            />
            <p className="text-xs text-muted-foreground">
              {"{report_name} and {generated_at} are replaced."}
            </p>
          </div>
        </>
      ) : null}
    </section>
  );
}
