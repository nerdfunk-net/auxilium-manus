"use client";

import { useCallback, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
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
import { Switch } from "@/components/ui/switch";
import type {
  PluginConfigPanelProps,
  PluginUIComponent,
} from "@/components/features/workflows/types/plugin-ui";

import { GitRepositorySelectDialog } from "@/components/features/workflow-steps/shared/git-repository-select-dialog";
import { GitRepositoryValue } from "@/components/features/workflow-steps/shared/git-repository-value";
import {
  NAUTOBOT_SOURCE_ID_KEY,
  nautobotSourceIdFromConfig,
} from "@/components/features/workflow-steps/shared/nautobot-source-config";
import { NautobotSourceSelectDialog } from "@/components/features/workflow-steps/shared/nautobot-source-select-dialog";
import {
  NautobotSourceStatus,
  SourceRow,
} from "@/components/features/workflow-steps/shared/source-row";
import { useNautobotSourceCredentials } from "@/hooks/queries/use-nautobot-source-credentials";

import {
  countConfiguredFields,
  modeFromConfig,
  overwriteFromConfig,
  parseAttributesConfig,
  parseGitConfig,
} from "./set-default-attributes-config";
import { SetDefaultAttributesDialog } from "./set-default-attributes-dialog";
import type { AttributesConfig, DefaultsMode } from "./types";
import { SetDefaultAttributesHelpPanel } from "./help-panel";

function SetDefaultAttributesConfigPanel({ config, onChange }: PluginConfigPanelProps) {
  const mode = useMemo(() => modeFromConfig(config), [config]);
  const overwrite = useMemo(() => overwriteFromConfig(config), [config]);
  const attributes = useMemo(() => parseAttributesConfig(config), [config]);
  const git = useMemo(() => parseGitConfig(config), [config]);
  const configuredCount = useMemo(() => countConfiguredFields(attributes), [attributes]);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [repositoryOpen, setRepositoryOpen] = useState(false);
  const [sourceOpen, setSourceOpen] = useState(false);

  const sourceId = useMemo(() => nautobotSourceIdFromConfig(config), [config]);
  const credentials = useNautobotSourceCredentials({ sourceId });

  const handleSourceChange = useCallback(
    (nextSourceId: string) => {
      onChange({ ...config, [NAUTOBOT_SOURCE_ID_KEY]: nextSourceId });
    },
    [config, onChange],
  );

  const handleModeChange = useCallback(
    (value: string) => {
      onChange({ ...config, mode: value as DefaultsMode });
    },
    [config, onChange],
  );

  const handleOverwriteChange = useCallback(
    (checked: boolean) => {
      onChange({ ...config, overwrite: checked });
    },
    [config, onChange],
  );

  const handleAttributesSave = useCallback(
    (next: AttributesConfig) => {
      onChange({ ...config, attributes: next });
    },
    [config, onChange],
  );

  const handleGitRepositoryChange = useCallback(
    (git_repository_id: number) => {
      onChange({ ...config, git: { ...git, git_repository_id } });
    },
    [config, git, onChange],
  );

  const handleFilenamePatternChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      onChange({ ...config, git: { ...git, filename_pattern: event.target.value } });
    },
    [config, git, onChange],
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">mode</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            string
          </Badge>
        </div>
        <Select value={mode} onValueChange={handleModeChange}>
          <SelectTrigger className="h-8 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="manual">Manual panel</SelectItem>
            <SelectItem value="git">Git repo (YAML)</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className="flex items-center justify-between gap-2">
        <Label className="font-mono text-xs font-medium">overwrite</Label>
        <Switch checked={overwrite} onCheckedChange={handleOverwriteChange} />
      </div>
      <p className="-mt-2 text-[11px] text-muted-foreground">
        {overwrite
          ? "Defaults replace values the device already has."
          : "Defaults only fill in fields the device doesn't already have."}
      </p>

      {mode === "manual" ? (
        <div className="space-y-1.5 border-t pt-3">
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
          <p className="pb-2 text-[11px] text-muted-foreground">
            Only used here, to list the tags and custom fields you can pick.
          </p>
          <div className="flex items-center gap-1.5">
            <span className="font-mono text-xs font-medium">attributes</span>
            <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
              object
            </Badge>
          </div>
          {configuredCount > 0 ? (
            <p className="text-[11px] text-muted-foreground">
              {configuredCount} field{configuredCount === 1 ? "" : "s"} configured
            </p>
          ) : (
            <p className="text-[11px] text-warning-foreground">No default fields configured yet</p>
          )}
          <Button
            className="h-7 w-full text-xs"
            size="sm"
            type="button"
            variant="outline"
            onClick={() => setDialogOpen(true)}
          >
            Edit Defaults
          </Button>
        </div>
      ) : (
        <div className="space-y-3 border-t pt-3">
          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5">
              <span className="font-mono text-xs font-medium">git_repository_id</span>
              <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
                git
              </Badge>
            </div>
            <GitRepositoryValue repositoryId={git.git_repository_id} />
            <Button
              className="h-7 w-full text-xs"
              size="sm"
              type="button"
              variant="outline"
              onClick={() => setRepositoryOpen(true)}
            >
              {git.git_repository_id !== null ? "Edit Repository" : "Configure Repository"}
            </Button>
          </div>

          <div className="space-y-1.5">
            <div className="flex items-center gap-1.5">
              <Label className="font-mono text-xs font-medium" htmlFor="set-default-attributes-filename-pattern">
                filename_pattern
              </Label>
              <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
                glob
              </Badge>
            </div>
            <Input
              id="set-default-attributes-filename-pattern"
              className="h-7 font-mono text-xs"
              placeholder="*.yaml"
              value={git.filename_pattern}
              onChange={handleFilenamePatternChange}
            />
            <p className="text-[11px] text-muted-foreground">
              Exactly one file must match (several matches fail the step). It must contain a
              top-level <span className="font-mono">devices</span> mapping of default values.
            </p>
          </div>
        </div>
      )}

      <SetDefaultAttributesDialog
        open={dialogOpen}
        value={config}
        onClose={() => setDialogOpen(false)}
        onChange={handleAttributesSave}
      />

      <NautobotSourceSelectDialog
        open={sourceOpen}
        selectedSourceId={sourceId}
        onClose={() => setSourceOpen(false)}
        onSave={handleSourceChange}
      />

      <GitRepositorySelectDialog
        open={repositoryOpen}
        selectedRepositoryId={git.git_repository_id}
        onClose={() => setRepositoryOpen(false)}
        onSave={handleGitRepositoryChange}
        idPrefix="set-default-attributes-git-repository"
        description="A configured Git repository is required. Choose which repository (from Settings → Git Repositories) this step should read the defaults YAML file from."
      />
    </div>
  );
}

export const SetDefaultAttributesPlugin: PluginUIComponent = {
  ConfigPanel: SetDefaultAttributesConfigPanel,
  HelpPanel: SetDefaultAttributesHelpPanel,
};
