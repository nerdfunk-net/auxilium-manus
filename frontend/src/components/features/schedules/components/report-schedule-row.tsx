"use client";

import { History, Pencil, Play, Trash2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { TableCell, TableRow } from "@/components/ui/table";

import type { ReportSchedule } from "../types/report-schedule";
import { describeTiming } from "./schedule-timing-fields";

function describeEmail(recipients: string[]): string {
  return recipients.length > 0 ? `Email to ${recipients.join(", ")}` : "Email";
}

function describeDelivery(schedule: ReportSchedule): string {
  const parts = [
    schedule.email ? describeEmail(schedule.email.to) : null,
    schedule.mattermost ? `Mattermost #${schedule.mattermost.channel_name}` : null,
  ];
  return parts.filter(Boolean).join(" · ") || "Snapshot only";
}

interface ReportScheduleRowProps {
  schedule: ReportSchedule;
  canWrite: boolean;
  runPending: boolean;
  onToggle: (schedule: ReportSchedule, enabled: boolean) => void;
  onHistory: (schedule: ReportSchedule) => void;
  onRun: (schedule: ReportSchedule) => void;
  onEdit: (schedule: ReportSchedule) => void;
  onDelete: (schedule: ReportSchedule) => void;
}

export function ReportScheduleRow({
  schedule,
  canWrite,
  runPending,
  onToggle,
  onHistory,
  onRun,
  onEdit,
  onDelete,
}: ReportScheduleRowProps) {
  const label = schedule.name || "schedule";
  const canManage = canWrite && schedule.can_manage;
  return (
    <TableRow>
      <TableCell className="font-medium">{schedule.name || "Schedule"}</TableCell>
      <TableCell>
        <Badge variant="secondary">Report</Badge>
      </TableCell>
      <TableCell>
        <Badge variant="outline">{schedule.report_name}</Badge>
      </TableCell>
      <TableCell className="text-muted-foreground">{describeTiming(schedule)}</TableCell>
      <TableCell className="max-w-[220px] truncate text-muted-foreground">
        {describeDelivery(schedule)}
      </TableCell>
      <TableCell className="text-muted-foreground">
        {schedule.last_triggered_at
          ? schedule.last_triggered_at.replace("T", " ").slice(0, 16)
          : "Never"}
        {schedule.last_status === "failed" ? (
          <Badge className="ml-2" variant="destructive">
            failed
          </Badge>
        ) : null}
      </TableCell>
      <TableCell className="text-right">
        <Switch
          checked={schedule.enabled}
          disabled={!canManage}
          onCheckedChange={(checked) => onToggle(schedule, checked)}
          aria-label={`Toggle ${label}`}
        />
      </TableCell>
      <TableCell>
        <div className="flex justify-end gap-1">
          <Button
            aria-label="Show history"
            title="History"
            size="icon"
            type="button"
            variant="ghost"
            onClick={() => onHistory(schedule)}
          >
            <History className="size-4" />
          </Button>
          {canManage ? (
            <>
              <Button
                aria-label="Run report now"
                title="Run now"
                size="icon"
                type="button"
                variant="ghost"
                disabled={runPending}
                onClick={() => onRun(schedule)}
              >
                <Play className="size-4" />
              </Button>
              <Button
                aria-label="Edit report schedule"
                size="icon"
                type="button"
                variant="ghost"
                onClick={() => onEdit(schedule)}
              >
                <Pencil className="size-4" />
              </Button>
              <Button
                aria-label="Delete report schedule"
                size="icon"
                type="button"
                variant="ghost"
                onClick={() => onDelete(schedule)}
              >
                <Trash2 className="size-4 text-destructive" />
              </Button>
            </>
          ) : null}
        </div>
      </TableCell>
    </TableRow>
  );
}
