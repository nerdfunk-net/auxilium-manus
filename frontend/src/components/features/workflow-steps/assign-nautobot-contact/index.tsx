"use client";

import { Plus } from "lucide-react";
import { useCallback, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type {
  PluginConfigPanelProps,
  PluginUIComponent,
} from "@/components/features/workflows/types/plugin-ui";
import {
  useNautobotContactRolesQuery,
  useNautobotContactsQuery,
  type NautobotContacts,
  type NautobotNamedObject,
} from "@/hooks/queries/use-nautobot-contacts-query";
import { useNautobotSourceCredentials } from "@/hooks/queries/use-nautobot-source-credentials";
import { useNautobotStatusesQuery } from "@/hooks/queries/use-nautobot-statuses-query";

import {
  NAUTOBOT_SOURCE_ID_KEY,
  nautobotSourceIdFromConfig,
} from "../shared/nautobot-source-config";
import { NautobotSourceSelectDialog } from "../shared/nautobot-source-select-dialog";
import { DryRunSwitch } from "../shared/nautobot-update-fields";
import { NautobotSourceStatus, SourceRow } from "../shared/source-row";
import { AssignmentRow } from "./assignment-row";
import {
  ASSIGNMENTS_KEY,
  DRY_RUN_KEY,
  EMPTY_ASSIGNMENT,
  MODE_KEY,
  assignmentsFromConfig,
  isComplete,
  modeFromConfig,
  type Assignment,
} from "./config";
import { AssignNautobotContactHelpPanel } from "./help-panel";

const NO_TARGETS: NautobotContacts = { contacts: [], teams: [] };
const NO_OBJECTS: NautobotNamedObject[] = [];

function AssignNautobotContactConfigPanel({
  config,
  onChange,
}: PluginConfigPanelProps) {
  const sourceId = useMemo(() => nautobotSourceIdFromConfig(config), [config]);
  const credentials = useNautobotSourceCredentials({ sourceId });
  const targets = useNautobotContactsQuery(sourceId);
  const roles = useNautobotContactRolesQuery(sourceId);
  const statuses = useNautobotStatusesQuery({
    sourceId,
    contentType: "extras.contactassociation",
  });
  const assignments = useMemo(() => assignmentsFromConfig(config), [config]);
  const mode = modeFromConfig(config);
  const dryRun = config[DRY_RUN_KEY] === true || config[DRY_RUN_KEY] === "true";
  const incomplete = assignments.length === 0 || !assignments.every(isComplete);

  const [sourceOpen, setSourceOpen] = useState(false);
  const openSource = useCallback(() => setSourceOpen(true), []);
  const closeSource = useCallback(() => setSourceOpen(false), []);

  const patch = useCallback(
    (key: string, value: unknown) => onChange({ ...config, [key]: value }),
    [config, onChange],
  );
  // Ids of one Nautobot mean nothing in another, so a new source drops the entries.
  const handleSourceChange = useCallback(
    (next: string) =>
      onChange({
        ...config,
        [NAUTOBOT_SOURCE_ID_KEY]: next,
        ...(next === sourceId ? {} : { [ASSIGNMENTS_KEY]: [] }),
      }),
    [config, onChange, sourceId],
  );
  const handleModeChange = useCallback(
    (next: string) => patch(MODE_KEY, next),
    [patch],
  );
  const handleDryRunChange = useCallback(
    (next: boolean) => patch(DRY_RUN_KEY, next),
    [patch],
  );
  const handleAdd = useCallback(
    () => patch(ASSIGNMENTS_KEY, [...assignments, EMPTY_ASSIGNMENT]),
    [assignments, patch],
  );
  const handleRowChange = useCallback(
    (index: number, next: Assignment) =>
      patch(
        ASSIGNMENTS_KEY,
        assignments.map((entry, i) => (i === index ? next : entry)),
      ),
    [assignments, patch],
  );
  const handleRemove = useCallback(
    (index: number) =>
      patch(
        ASSIGNMENTS_KEY,
        assignments.filter((_entry, i) => i !== index),
      ),
    [assignments, patch],
  );
  const loadFailed = targets.isError || roles.isError || statuses.isError;

  return (
    <div className="flex flex-col gap-4">
      <SourceRow
        label={NAUTOBOT_SOURCE_ID_KEY}
        badge="nautobot"
        sourceId={sourceId}
        onOpen={openSource}
        status={
          <NautobotSourceStatus
            isReady={credentials.isReady}
            isLoading={credentials.isLoading}
            url={credentials.url}
          />
        }
      />

      <div className="space-y-1.5">
        <span className="font-mono text-xs font-medium">{MODE_KEY}</span>
        <Select value={mode} onValueChange={handleModeChange}>
          <SelectTrigger
            className="h-8 text-xs focus:ring-step/40"
            aria-label={MODE_KEY}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="add" className="text-xs">
              Add
            </SelectItem>
            <SelectItem value="replace" className="text-xs">
              Replace
            </SelectItem>
          </SelectContent>
        </Select>
        <p className="text-[11px] leading-4 text-muted-foreground">
          {mode === "replace"
            ? "Removes every other contact and team of the device."
            : "Keeps the contacts and teams the device already has."}
        </p>
      </div>

      <div className="space-y-1.5">
        <span className="font-mono text-xs font-medium">{ASSIGNMENTS_KEY}</span>
        {loadFailed ? (
          <p className="text-[11px] text-warning-foreground">
            Could not load contacts, roles or statuses from Nautobot.
          </p>
        ) : null}
        {incomplete ? (
          <p className="text-[11px] text-warning-foreground">
            Each entry needs a contact or team, a role and a status.
          </p>
        ) : null}
        {assignments.map((assignment, index) => (
          <AssignmentRow
            // Rows have no identity of their own; they are fully controlled.
            key={index}
            index={index}
            assignment={assignment}
            targets={targets.data ?? NO_TARGETS}
            roles={roles.data ?? NO_OBJECTS}
            statuses={statuses.data ?? NO_OBJECTS}
            onChange={handleRowChange}
            onRemove={handleRemove}
          />
        ))}
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-7 w-full text-xs"
          onClick={handleAdd}
        >
          <Plus className="size-3.5" aria-hidden />
          Add contact or team
        </Button>
      </div>

      <DryRunSwitch
        description="Write nothing; list per device what would change."
        checked={dryRun}
        onCheckedChange={handleDryRunChange}
      />

      <NautobotSourceSelectDialog
        open={sourceOpen}
        selectedSourceId={sourceId}
        onClose={closeSource}
        onSave={handleSourceChange}
      />
    </div>
  );
}

export const AssignNautobotContactPlugin: PluginUIComponent = {
  ConfigPanel: AssignNautobotContactConfigPanel,
  HelpPanel: AssignNautobotContactHelpPanel,
};
