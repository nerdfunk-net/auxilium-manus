"use client";

import { useCallback, useState } from "react";

import { formatRecipients } from "@/components/features/reports/utils/recipients";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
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
import {
  useReportDefinitionQuery,
  useReportDefinitionsQuery,
} from "@/hooks/queries/use-report-definitions-query";
import { useToast } from "@/hooks/use-toast";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { EmailFields, MattermostFields } from "../components/report-delivery-fields";
import {
  DEFAULT_TIMING,
  ScheduleTimingFields,
  describeTimingRun,
  timingFromSchedule,
  timingPayload,
  type TimingValue,
} from "../components/schedule-timing-fields";
import { useReportScheduleMutations } from "../hooks/use-report-schedule-mutations";
import type { ReportSchedule, ReportScheduleInput } from "../types/report-schedule";
import {
  emailForm,
  emailPayload,
  mattermostForm,
  mattermostPayload,
  recipientsProblem,
} from "../utils/report-delivery";

interface ReportScheduleEditorDialogProps {
  onOpenChange: (open: boolean) => void;
  /** When set, the dialog edits this schedule. The parent mounts it fresh per open. */
  schedule?: ReportSchedule | null;
}

export function ReportScheduleEditorDialog({
  onOpenChange,
  schedule = null,
}: ReportScheduleEditorDialogProps) {
  const isEdit = schedule !== null;
  const { toast } = useToast();
  const { createSchedule, updateSchedule } = useReportScheduleMutations();
  const user = useAuthStore((state) => state.user);
  // A delivery the user may not set up is neither shown nor sent, so a stored one is kept.
  const canMail =
    hasPermission(user, "mail", "send") && hasPermission(user, "reports", "send");
  const canMattermost = hasPermission(user, "sources.mattermost", "read");

  const definitions = useReportDefinitionsQuery();
  const [definitionId, setDefinitionId] = useState<number | null>(
    schedule?.definition_id ?? null,
  );
  const definition = useReportDefinitionQuery(definitionId);
  const suggested = formatRecipients(definition.data?.default_recipients ?? []);

  const [name, setName] = useState(schedule?.name ?? "");
  const [enabled, setEnabled] = useState(schedule?.enabled ?? true);
  const [timing, setTiming] = useState<TimingValue>(() =>
    schedule
      ? timingFromSchedule(schedule.schedule_type, schedule.cron_expression, schedule.run_at)
      : DEFAULT_TIMING,
  );
  const [email, setEmail] = useState(() => emailForm(schedule?.email ?? null));
  const [mattermost, setMattermost] = useState(() => mattermostForm(schedule?.mattermost ?? null));
  const recipientsText = email.recipients ?? suggested;
  const pending = createSchedule.isPending || updateSchedule.isPending;

  const handleDefinitionChange = useCallback((value: string) => {
    setDefinitionId(Number(value));
  }, []);

  const handleSubmit = () => {
    const fail = (description: string) => toast({ description, variant: "destructive" });
    if (definitionId === null) return fail("Select a report.");
    const timingFields = timingPayload(timing);
    if ("problem" in timingFields) return fail(timingFields.problem);
    const data: ReportScheduleInput = {
      definition_id: definitionId,
      name: name.trim() || null,
      enabled,
      ...timingFields,
    };
    if (canMail) {
      const delivery = emailPayload(email, recipientsText);
      if (delivery && "problem" in delivery) return fail(delivery.problem);
      data.email = delivery;
    }
    if (canMattermost) {
      const delivery = mattermostPayload(mattermost);
      if (delivery && "problem" in delivery) return fail(delivery.problem);
      data.mattermost = delivery;
    }
    const options = { onSuccess: () => onOpenChange(false) };
    if (schedule) updateSchedule.mutate({ id: schedule.id, data }, options);
    else createSchedule.mutate(data, options);
  };

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[88vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl">
        <DialogHeader className="border-b px-6 py-4">
          <DialogTitle>{isEdit ? "Edit report schedule" : "New report schedule"}</DialogTitle>
          <DialogDescription>
            Generate a saved report on a timer. An incomplete report is kept but not delivered.
          </DialogDescription>
        </DialogHeader>

        <div className="grid flex-1 gap-6 overflow-y-auto px-6 py-5 sm:grid-cols-2">
          <div className="space-y-4">
            <div className="grid gap-1">
              <Label className="text-xs">Report</Label>
              <Select
                value={definitionId === null ? "" : String(definitionId)}
                onValueChange={handleDefinitionChange}
              >
                <SelectTrigger aria-label="Report">
                  <SelectValue placeholder="Select a report" />
                </SelectTrigger>
                <SelectContent>
                  {(definitions.data ?? []).map((report) => (
                    <SelectItem key={report.id} value={String(report.id)}>
                      {report.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-1">
              <Label className="text-xs" htmlFor="report-schedule-name">
                Name
              </Label>
              <Input
                id="report-schedule-name"
                maxLength={120}
                placeholder="e.g. Weekly fleet report"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </div>
            <ScheduleTimingFields value={timing} onChange={setTiming} />
            <p className="rounded-md border bg-muted/30 px-3 py-2 text-[13px]">
              {describeTimingRun(timing).utc}
            </p>
            <div className="flex items-center justify-between gap-2 rounded-md border px-3 py-2">
              <Label className="text-xs" htmlFor="report-schedule-enabled">
                Enabled
              </Label>
              <Switch
                id="report-schedule-enabled"
                checked={enabled}
                onCheckedChange={setEnabled}
              />
            </div>
          </div>

          <div className="space-y-4">
            <p className="text-xs text-muted-foreground">
              The report is always stored under Reports. Delivery is optional.
            </p>
            {canMail ? (
              <EmailFields
                value={email}
                suggestedRecipients={suggested}
                problem={email.enabled ? recipientsProblem(recipientsText) : null}
                onChange={setEmail}
              />
            ) : null}
            {canMattermost ? (
              <MattermostFields value={mattermost} onChange={setMattermost} />
            ) : null}
          </div>
        </div>

        <DialogFooter className="border-t px-6 py-4">
          <Button variant="outline" onClick={() => onOpenChange(false)} type="button">
            Cancel
          </Button>
          <Button onClick={handleSubmit} disabled={pending} type="button">
            {pending ? "Saving…" : isEdit ? "Save schedule" : "Add schedule"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
