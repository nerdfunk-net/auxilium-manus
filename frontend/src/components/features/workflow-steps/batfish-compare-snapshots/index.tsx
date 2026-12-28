"use client";

import { useCallback } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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

import { BatfishDirectTargetFields } from "../shared/batfish-direct-target-fields";
import { CheckboxField } from "../shared/checkbox-field";
import { BatfishCompareSnapshotsHelpPanel } from "./help-panel";

const CHECKS = [
  { key: "routes", description: "Routing table entries" },
  { key: "bgp", description: "BGP sessions and peer configuration" },
  { key: "ospf", description: "OSPF processes, interfaces and sessions" },
  { key: "interfaces", description: "Interface properties, descriptions included" },
  { key: "acl", description: "ACL behaviour, added and removed ACLs" },
  { key: "reachability", description: "Flows that succeed in only one snapshot" },
] as const;

const ALL_CHECKS: string[] = CHECKS.map((check) => check.key);

function checksFromConfig(config: Record<string, unknown>): string[] {
  const raw = config.checks;
  return Array.isArray(raw)
    ? raw.filter((item): item is string => typeof item === "string")
    : ALL_CHECKS;
}

function BatfishCompareSnapshotsConfigPanel({ config, onChange }: PluginConfigPanelProps) {
  const reference = config.reference === "baseline" ? "baseline" : "previous";
  const outputKey = typeof config.output_key === "string" ? config.output_key : "";
  const checks = checksFromConfig(config);

  const handleReferenceChange = useCallback(
    (value: string) => onChange({ ...config, reference: value }),
    [config, onChange],
  );

  const handleCheckChange = useCallback(
    (key: string, on: boolean) => {
      const selected = checksFromConfig(config);
      const next = ALL_CHECKS.filter((check) =>
        check === key ? on : selected.includes(check),
      );
      onChange({ ...config, checks: next });
    },
    [config, onChange],
  );

  const handleOutputKeyChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) =>
      onChange({ ...config, output_key: event.target.value }),
    [config, onChange],
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="space-y-1.5">
        <Label className="font-mono text-xs font-medium">reference</Label>
        <Select value={reference} onValueChange={handleReferenceChange}>
          <SelectTrigger className="h-8 text-xs" aria-label="reference">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="previous">Previous snapshot</SelectItem>
            <SelectItem value="baseline">Baseline</SelectItem>
          </SelectContent>
        </Select>
        <p className="text-[11px] leading-4 text-muted-foreground">
          {reference === "baseline"
            ? "Set the baseline under Settings, Sources, Batfish, Manage."
            : "The snapshot created just before the one being compared."}
        </p>
      </div>

      <div className="space-y-2">
        <span className="font-mono text-xs font-medium">checks</span>
        {CHECKS.map((check) => (
          <CheckboxField
            key={check.key}
            id={`batfish-compare-${check.key}`}
            label={check.key}
            description={check.description}
            checked={checks.includes(check.key)}
            onCheckedChange={(on) => handleCheckChange(check.key, on)}
          />
        ))}
        {checks.length === 0 ? (
          <p className="text-[11px] text-warning-foreground">Select at least one check</p>
        ) : null}
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="batfish-compare-output-key" className="font-mono text-xs font-medium">
          output_key
        </Label>
        <Input
          id="batfish-compare-output-key"
          value={outputKey}
          onChange={handleOutputKeyChange}
          placeholder="batfish_diff"
          className="h-8 font-mono text-xs"
        />
      </div>

      <BatfishDirectTargetFields config={config} onChange={onChange} allowRunParam />
    </div>
  );
}

export const BatfishCompareSnapshotsPlugin: PluginUIComponent = {
  ConfigPanel: BatfishCompareSnapshotsConfigPanel,
  HelpPanel: BatfishCompareSnapshotsHelpPanel,
};
