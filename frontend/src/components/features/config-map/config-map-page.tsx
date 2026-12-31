"use client";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { DevicePicker } from "@/components/shared/device-picker";
import {
  useConfigMapQuery,
  useConfigRepositoriesQuery,
} from "@/hooks/queries/use-config-map-queries";
import { useNautobotConfiguredSourcesQuery } from "@/hooks/queries/use-nautobot-configured-sources-query";

import { ConfigMindMap } from "./components/config-mind-map";
import { useConfigMapStore } from "./stores/config-map-store";
import type { ConfigKind, ConfigRepository } from "./types/config-map";

const NO_REPOSITORIES: ConfigRepository[] = [];

interface ChoiceProps {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
}

function Choice({ label, value, options, onChange }: ChoiceProps) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger aria-label={label} className="w-44">
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option} value={option}>
            {option}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function ConfigMapPage() {
  const sources = useNautobotConfiguredSourcesQuery();
  const chosenSource = useConfigMapStore((state) => state.sourceId);
  const setChosenSource = useConfigMapStore((state) => state.setSourceId);
  const chosenRepository = useConfigMapStore((state) => state.repository);
  const setChosenRepository = useConfigMapStore((state) => state.setRepository);
  const chosenKind = useConfigMapStore((state) => state.kind);
  const setChosenKind = useConfigMapStore((state) => state.setKind);
  const device = useConfigMapStore((state) => state.device);
  const setDevice = useConfigMapStore((state) => state.setDevice);

  const sourceIds = sources.data?.map((source) => source.source_id) ?? [];
  const sourceId = chosenSource || (sourceIds[0] ?? "");
  const repositoryQuery = useConfigRepositoriesQuery(sourceId);
  const repositories = repositoryQuery.data ?? NO_REPOSITORIES;
  const repository =
    repositories.find((entry) => entry.name === chosenRepository) ?? repositories[0];
  const kind = repository?.kinds.includes(chosenKind) ? chosenKind : repository?.kinds[0];

  const map = useConfigMapQuery(
    device && repository && kind
      ? { sourceId, deviceName: device.name, kind, repository: repository.name }
      : null,
  );
  const error = sources.error ?? repositoryQuery.error ?? map.error;

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 p-4">
      <div>
        <h1 className="text-xl font-semibold">Config Map</h1>
        <p className="text-sm text-muted-foreground">
          A mind map of a device&apos;s backed-up configuration. Secrets are hidden.
        </p>
      </div>
      <div className="flex flex-wrap items-start gap-2">
        {sourceIds.length > 1 ? (
          <Choice
            label="Nautobot source"
            value={sourceId}
            options={sourceIds}
            onChange={setChosenSource}
          />
        ) : null}
        <DevicePicker sourceId={sourceId} selected={device} onSelect={setDevice} />
        {repositories.length > 1 && repository ? (
          <Choice
            label="Repository"
            value={repository.name}
            options={repositories.map((entry) => entry.name)}
            onChange={setChosenRepository}
          />
        ) : null}
        {repository && repository.kinds.length > 1 && kind ? (
          <Choice
            label="Configuration"
            value={kind}
            options={repository.kinds}
            onChange={(value) => setChosenKind(value as ConfigKind)}
          />
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error.message}
        </p>
      ) : null}
      {sources.data && sourceIds.length === 0 ? (
        <p className="text-sm text-muted-foreground">No Nautobot source is configured.</p>
      ) : null}
      {repositoryQuery.data && repositories.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No git repository has a config backup path configured.
        </p>
      ) : null}
      {map.isFetching ? (
        <p className="text-sm text-muted-foreground">Reading the configuration…</p>
      ) : null}
      {map.data ? (
        // A new device or file starts with a fresh map and an empty search.
        <ConfigMindMap
          key={`${device?.id}/${map.data.repository}/${kind}`}
          viewKey={`${sourceId}/${device?.id}/${map.data.repository}/${kind}`}
          data={map.data}
        />
      ) : null}
    </div>
  );
}
