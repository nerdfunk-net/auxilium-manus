"use client";

import { useCallback, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useBatfishNetworksQuery } from "@/hooks/queries/use-batfish-networks-query";
import { useBatfishSnapshotsQuery } from "@/hooks/queries/use-batfish-snapshots-query";

import { BatfishSourceSelectDialog } from "./batfish-source-select-dialog";
import { batfishSourceIdFromConfig, BATFISH_SOURCE_ID_KEY } from "./batfish-source-config";

const NETWORK_KEY = "network";
const SNAPSHOT_KEY = "snapshot";
const NETWORK_SOURCE_KEY = "network_source";
const NETWORK_PARAM_KEY = "network_param";
// The same name Init Batfish Snapshot proposes, so one run input serves both steps.
const DEFAULT_NETWORK_PARAM = "network_name";

function stringFromConfig(config: Record<string, unknown>, key: string): string {
  const raw = config[key];
  return typeof raw === "string" ? raw : "";
}

interface BatfishDirectTargetFieldsProps {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
  /** Offer "Run parameter" for the network. Only for steps whose executor resolves it. */
  allowRunParam?: boolean;
}

/**
 * Shared "query a network directly" block for the Batfish query/fact steps
 * (Routing Table, Path Check, ACL Check, Validate Facts, Extract Facts):
 * optional batfish_source_id + network (+ snapshot) fields that bypass an
 * upstream Init Batfish Snapshot step's run metadata when both source and
 * network are set. Network/snapshot are fetched dropdowns once a source is
 * chosen (GET .../networks, .../networks/{network}/snapshots), falling back
 * to free-text entry when the coordinator has none, is unreachable, or the
 * operator wants to type a value that hasn't been created yet.
 */
export function BatfishDirectTargetFields({
  config,
  onChange,
  allowRunParam = false,
}: BatfishDirectTargetFieldsProps) {
  const sourceId = batfishSourceIdFromConfig(config);
  const network = stringFromConfig(config, NETWORK_KEY);
  const snapshot = stringFromConfig(config, SNAPSHOT_KEY);
  const [sourceOpen, setSourceOpen] = useState(false);
  const [networkManual, setNetworkManual] = useState(false);
  const [snapshotManual, setSnapshotManual] = useState(false);
  const fromRunParam = allowRunParam && config[NETWORK_SOURCE_KEY] === "run_param";
  const networkParam = stringFromConfig(config, NETWORK_PARAM_KEY);

  const { data: networksData } = useBatfishNetworksQuery(sourceId);
  const networks = networksData?.networks ?? [];
  const { data: snapshotsData } = useBatfishSnapshotsQuery(sourceId, fromRunParam ? "" : network);
  const snapshots = snapshotsData?.snapshots ?? [];

  const networkPickerAvailable = !fromRunParam && sourceId && networks.length > 0;
  const snapshotPickerAvailable =
    !fromRunParam && sourceId && Boolean(network) && snapshots.length > 0;
  const showNetworkPicker = networkPickerAvailable && !networkManual;
  const showSnapshotPicker = snapshotPickerAvailable && !snapshotManual;

  const handleSourceIdChange = useCallback(
    (newSourceId: string) => onChange({ ...config, [BATFISH_SOURCE_ID_KEY]: newSourceId }),
    [config, onChange],
  );

  // Locks into manual mode on the first keystroke -- otherwise, if the
  // networks/snapshots list finishes loading mid-typing, the picker swaps
  // back in under the user's cursor (losing focus and, in some browsers,
  // triggering an autofill-suggestions dropdown of every partial value
  // typed so far).
  const handleNetworkInputChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      setNetworkManual(true);
      onChange({ ...config, [NETWORK_KEY]: event.target.value });
    },
    [config, onChange],
  );

  const handleSnapshotInputChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      setSnapshotManual(true);
      onChange({ ...config, [SNAPSHOT_KEY]: event.target.value });
    },
    [config, onChange],
  );

  const handleNetworkSelect = useCallback(
    (value: string) => {
      // Clear the snapshot when picking a different network -- a snapshot
      // name from the previous network wouldn't be valid here.
      onChange({ ...config, [NETWORK_KEY]: value, [SNAPSHOT_KEY]: "" });
    },
    [config, onChange],
  );

  const handleSnapshotSelect = useCallback(
    (value: string) => onChange({ ...config, [SNAPSHOT_KEY]: value }),
    [config, onChange],
  );

  const handleNetworkSourceChange = useCallback(
    (value: string) => {
      const source = value === "run_param" ? "run_param" : "fixed";
      // A snapshot name belongs to one network, so it does not survive the switch.
      onChange({
        ...config,
        [SNAPSHOT_KEY]: "",
        [NETWORK_SOURCE_KEY]: source,
        ...(source === "run_param" && !networkParam.trim()
          ? { [NETWORK_PARAM_KEY]: DEFAULT_NETWORK_PARAM }
          : {}),
      });
    },
    [config, networkParam, onChange],
  );

  const handleNetworkParamChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) =>
      onChange({ ...config, [NETWORK_PARAM_KEY]: event.target.value }),
    [config, onChange],
  );

  // Back to "neither": the step then reads the snapshot an upstream Init Batfish Snapshot
  // step created in this run (its default network manus-workflow-<id> included).
  const handleUseRunSnapshot = useCallback(() => {
    setNetworkManual(false);
    setSnapshotManual(false);
    onChange({
      ...config,
      [BATFISH_SOURCE_ID_KEY]: "",
      [NETWORK_KEY]: "",
      [SNAPSHOT_KEY]: "",
      ...(allowRunParam ? { [NETWORK_SOURCE_KEY]: "fixed", [NETWORK_PARAM_KEY]: "" } : {}),
    });
  }, [allowRunParam, config, onChange]);

  const target = fromRunParam ? networkParam.trim() : network;
  // Run-parameter mode is a direct target even while blank: the step never falls back.
  const hasDirectTarget = fromRunParam || Boolean(sourceId || target || snapshot);
  const halfConfigured = fromRunParam
    ? !sourceId || !target
    : Boolean(sourceId) !== Boolean(target);

  return (
    <div className="space-y-4 border-t pt-3">
      <div className="space-y-0.5">
        <span className="font-mono text-xs font-medium">Query a network directly</span>
        <p className="text-[11px] leading-4 text-muted-foreground">
          Optional. Leave blank to use the snapshot from an upstream Init Batfish Snapshot
          step in this run. Set Source and Network together to query any network directly —
          this always overrides the run&apos;s own snapshot when set.
        </p>
        {hasDirectTarget ? (
          <Button
            className="h-7 w-full text-xs"
            size="sm"
            type="button"
            variant="ghost"
            onClick={handleUseRunSnapshot}
          >
            Use this run&apos;s snapshot (clear source, network and snapshot)
          </Button>
        ) : null}
        {halfConfigured ? (
          <p role="alert" className="text-[11px] leading-4 text-destructive">
            Set both Source and {fromRunParam ? "the parameter name" : "Network"}, or clear them
            to use this run&apos;s snapshot. The step refuses one without the other.
          </p>
        ) : null}
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">{BATFISH_SOURCE_ID_KEY}</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            batfish
          </Badge>
        </div>
        {sourceId ? (
          <p className="font-mono text-[11px] text-muted-foreground">{sourceId}</p>
        ) : (
          <p className="text-[11px] text-muted-foreground">Not set</p>
        )}
        <Button
          className="h-7 w-full text-xs"
          size="sm"
          type="button"
          variant="outline"
          onClick={() => setSourceOpen(true)}
        >
          {sourceId ? "Change source" : "Choose source"}
        </Button>
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <span className="font-mono text-xs font-medium">{NETWORK_KEY}</span>
            <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
              {fromRunParam ? "run parameter" : "string"}
            </Badge>
          </div>
          {allowRunParam ? (
            <Tabs
              value={fromRunParam ? "run_param" : "fixed"}
              onValueChange={handleNetworkSourceChange}
            >
              <TabsList className="h-7">
                <TabsTrigger className="h-5 px-2 text-[11px]" value="fixed">
                  Fixed
                </TabsTrigger>
                <TabsTrigger className="h-5 px-2 text-[11px]" value="run_param">
                  Run parameter
                </TabsTrigger>
              </TabsList>
            </Tabs>
          ) : null}
        </div>
        {fromRunParam ? (
          <>
            <Input
              value={networkParam}
              onChange={handleNetworkParamChange}
              placeholder={DEFAULT_NETWORK_PARAM}
              className="h-8 font-mono text-xs"
              autoComplete="off"
            />
            <p className="text-[11px] leading-4 text-muted-foreground">
              Name of a string run parameter. It is declared on the workflow automatically and
              its value is entered per run or per schedule. The step fails when it is empty.
            </p>
          </>
        ) : showNetworkPicker ? (
          <Select value={network || ""} onValueChange={handleNetworkSelect}>
            <SelectTrigger className="h-8 text-xs">
              <SelectValue placeholder="Choose a network…" />
            </SelectTrigger>
            <SelectContent>
              {networks.map((name) => (
                <SelectItem key={name} value={name}>
                  {name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <Input
            value={network}
            onChange={handleNetworkInputChange}
            placeholder="e.g. manus-production"
            className="h-8 font-mono text-xs"
            autoComplete="off"
          />
        )}
        {networkPickerAvailable ? (
          <button
            type="button"
            onClick={() => setNetworkManual((current) => !current)}
            className="text-[10px] text-muted-foreground underline hover:text-foreground"
          >
            {networkManual ? "Choose from list" : "Enter manually"}
          </button>
        ) : null}
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">{SNAPSHOT_KEY}</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            string
          </Badge>
        </div>
        {showSnapshotPicker ? (
          <Select value={snapshot || ""} onValueChange={handleSnapshotSelect}>
            <SelectTrigger className="h-8 text-xs">
              <SelectValue placeholder="(most recent)" />
            </SelectTrigger>
            <SelectContent>
              {snapshots.map((snap) => (
                <SelectItem key={snap.name} value={snap.name}>
                  {snap.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <Input
            value={snapshot}
            onChange={handleSnapshotInputChange}
            placeholder="(most recent)"
            className="h-8 font-mono text-xs"
            autoComplete="off"
          />
        )}
        {snapshotPickerAvailable ? (
          <button
            type="button"
            onClick={() => setSnapshotManual((current) => !current)}
            className="text-[10px] text-muted-foreground underline hover:text-foreground"
          >
            {snapshotManual ? "Choose from list" : "Enter manually"}
          </button>
        ) : sourceId && !network && !fromRunParam ? (
          <p className="text-[11px] leading-4 text-muted-foreground">
            Pick or enter a network above first.
          </p>
        ) : null}
      </div>

      <BatfishSourceSelectDialog
        open={sourceOpen}
        selectedSourceId={sourceId}
        onClose={() => setSourceOpen(false)}
        onSave={handleSourceIdChange}
      />
    </div>
  );
}
