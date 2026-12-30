"use client";

import { Search } from "lucide-react";
import { useCallback, useMemo, useState } from "react";

import type {
  PluginConfigPanelProps,
  PluginUIComponent,
} from "@/components/features/workflows/types/plugin-ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useNautobotSourceCredentials } from "@/hooks/queries/use-nautobot-source-credentials";

import { AttributePathPicker } from "../shared/attribute-path-picker";
import { stringField } from "../shared/config-field-helpers";
import {
  NAUTOBOT_SOURCE_ID_KEY,
  nautobotSourceIdFromConfig,
} from "../shared/nautobot-source-config";
import { NautobotSourceSelectDialog } from "../shared/nautobot-source-select-dialog";
import { NautobotSourceStatus, SourceRow } from "../shared/source-row";
import { SwitchField } from "../shared/switch-field";
import {
  CABLE_STATUS_KEY,
  DRY_RUN_KEY,
  MODE_KEY,
  MODE_OPTIONS,
  NEIGHBORS_PATH_KEY,
  NO_PATH_PROBLEM,
  SYNC_SCOPE_KEY,
  SYNC_SCOPE_OPTIONS,
  configProblems,
  isDryRun,
  modeFromConfig,
  syncScopeFromConfig,
} from "./config";
import { UpdateNautobotCableHelpPanel } from "./help-panel";

interface OptionFieldProps {
  configKey: string;
  value: string;
  options: ReadonlyArray<{ value: string; label: string }>;
  onValueChange: (value: string) => void;
}

function OptionField({ configKey, value, options, onValueChange }: OptionFieldProps) {
  return (
    <div className="space-y-1">
      <Label className="font-mono text-xs font-medium">{configKey}</Label>
      <Select value={value} onValueChange={onValueChange}>
        <SelectTrigger className="h-8 text-xs focus:ring-step/40" aria-label={configKey}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((option) => (
            <SelectItem key={option.value} value={option.value} className="text-xs">
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

function UpdateNautobotCableConfigPanel({
  nodeId,
  config,
  onChange,
  workflowNodes,
  workflowEdges,
}: PluginConfigPanelProps) {
  const sourceId = useMemo(() => nautobotSourceIdFromConfig(config), [config]);
  const credentials = useNautobotSourceCredentials({ sourceId });
  const [sourceOpen, setSourceOpen] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const closeSource = useCallback(() => setSourceOpen(false), []);
  const closePicker = useCallback(() => setPickerOpen(false), []);

  const patch = useCallback(
    (key: string, value: unknown) => onChange({ ...config, [key]: value }),
    [config, onChange],
  );
  const handleSourceChange = useCallback(
    (next: string) => patch(NAUTOBOT_SOURCE_ID_KEY, next),
    [patch],
  );
  const handlePathSelect = useCallback(
    (path: string) => {
      patch(NEIGHBORS_PATH_KEY, path);
      setPickerOpen(false);
    },
    [patch],
  );

  const mode = modeFromConfig(config);
  const modeHint = MODE_OPTIONS.find((option) => option.value === mode)?.description;

  return (
    <div className="flex flex-col gap-4">
      <SourceRow
        label={NAUTOBOT_SOURCE_ID_KEY}
        badge="nautobot"
        sourceId={sourceId}
        onOpen={() => setSourceOpen(true)}
        status={
          <NautobotSourceStatus
            isReady={credentials.isReady}
            isLoading={credentials.isLoading}
            url={credentials.url}
          />
        }
      />

      <div className="space-y-1">
        <Label htmlFor={NEIGHBORS_PATH_KEY} className="font-mono text-xs font-medium">
          {NEIGHBORS_PATH_KEY}
        </Label>
        <div className="flex items-center gap-1.5">
          <Input
            id={NEIGHBORS_PATH_KEY}
            className="h-8 font-mono text-xs"
            placeholder="parsed.<step>.<command>.parsed"
            value={stringField(config, NEIGHBORS_PATH_KEY)}
            onChange={(event) => patch(NEIGHBORS_PATH_KEY, event.target.value)}
          />
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="size-8 shrink-0"
            onClick={() => setPickerOpen(true)}
            title="Browse attributes"
          >
            <Search className="size-3.5" />
          </Button>
        </div>
        <p className="text-[11px] text-muted-foreground">
          Parsed output of <span className="font-mono">show cdp neighbors detail</span>.
        </p>
        {configProblems(config).includes(NO_PATH_PROBLEM) ? (
          <p className="text-[11px] text-warning-foreground">Choose the neighbor list to read.</p>
        ) : null}
      </div>

      <div className="space-y-1">
        <OptionField
          configKey={MODE_KEY}
          value={mode}
          options={MODE_OPTIONS}
          onValueChange={(next) => patch(MODE_KEY, next)}
        />
        <p className="text-[11px] text-muted-foreground">{modeHint}</p>
      </div>

      {mode === "sync" ? (
        <OptionField
          configKey={SYNC_SCOPE_KEY}
          value={syncScopeFromConfig(config)}
          options={SYNC_SCOPE_OPTIONS}
          onValueChange={(next) => patch(SYNC_SCOPE_KEY, next)}
        />
      ) : null}

      <div className="space-y-1">
        <Label htmlFor={CABLE_STATUS_KEY} className="font-mono text-xs font-medium">
          {CABLE_STATUS_KEY}
        </Label>
        <Input
          id={CABLE_STATUS_KEY}
          className="h-8 text-xs"
          placeholder="Connected"
          value={stringField(config, CABLE_STATUS_KEY)}
          onChange={(event) => patch(CABLE_STATUS_KEY, event.target.value)}
        />
      </div>

      <SwitchField
        id={DRY_RUN_KEY}
        label={DRY_RUN_KEY}
        checked={isDryRun(config)}
        onCheckedChange={(next) => patch(DRY_RUN_KEY, next)}
        description="Write nothing; list per device what would be created, deleted, kept and skipped."
      />

      <NautobotSourceSelectDialog
        open={sourceOpen}
        selectedSourceId={sourceId}
        onClose={closeSource}
        onSave={handleSourceChange}
      />
      <AttributePathPicker
        open={pickerOpen}
        onClose={closePicker}
        onSelect={handlePathSelect}
        nodeId={nodeId}
        workflowNodes={workflowNodes ?? []}
        workflowEdges={workflowEdges ?? []}
      />
    </div>
  );
}

export const UpdateNautobotCablePlugin: PluginUIComponent = {
  ConfigPanel: UpdateNautobotCableConfigPanel,
  HelpPanel: UpdateNautobotCableHelpPanel,
};
